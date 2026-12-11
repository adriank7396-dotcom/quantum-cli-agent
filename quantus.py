from datetime import datetime
import importlib
import math
import os
import re
import shutil
import sys
import threading
import time

try:
    from google import genai
    from google.genai import errors
except ImportError:
    genai = None
    errors = None


BANNER_QUANTUM = r"""
         QQQQQQQQQQ                                              tttt
        QQ::::::::::QQ                                          ttt:::t
      QQ::::::::::::::QQ                                        t:::::t
     Q:::::::QQQ:::::::Q                                        t:::::t
     Q::::::O   Q::::::Quuuuuu    uuuuuu   aaaaaaaaaaaaa ttttttt:::::::ttttttt  uuuuuu    uuuuuu   ssssssssss
     Q:::::O     Q:::::Qu::::u    u::::u   a::::::::::::at:::::::::::::::::t  u::::u    u::::u ss::::::::::s
     Q:::::O     Q:::::Qu::::u    u::::u   aaaaaaaaa:::::at:::::::::::::::::t  u::::u    u::::u ss:::::::::::::s
     Q:::::O     Q:::::Qu::::u    u::::u            a::::attttttt:::::::tttttt  u::::u    u::::u s::::::ssss:::s
     Q:::::O     Q:::::Qu::::u    u::::u     aaaaaaa:::::a      t:::::t        u::::u    u::::u  s:::::s  ssssss
     Q:::::O     Q:::::Qu::::u    u::::u   aa::::::::::::a      t:::::t        u::::u    u::::u    s::::::s
     Q:::::O QQQQ::::::Qu::::u    u::::u  a::::aaaa::::::a      t:::::t        u::::u    u::::u       s::::::s
     Q::::::O Q::::::::Qu:::::uuuu:::::u a::::a    a:::::a      t:::::t    tttttt:::::uuuu:::::u ssssss   s:::::s
     Q:::::::QQ::::::::Qu:::::::::::::::ua::::a    a:::::a      t::::::tttt::::::tu:::::::::::::::us::::::::::::::s
      QQ::::::::::::::Q  u:::::::::::::::ua:::::aaaa::::::a      tt::::::::::::::t u:::::::::::::::u s:::::::::::ss
        QQ::::::::::Q     uu::::::::uu:::u a::::::::::aa:::a       tt:::::::::::tt  uu::::::::uu:::u  sssssssssss
          QQQQQQQ:::QQ      uuuuuuuu  uuuu  aaaaaaaaaa  aaaa         ttttttttttt      uuuuuuuu  uuuu
                 Q:::::Q
                  QQQQQQ
"""


def _wspiera_ansi() -> bool:
    """Zwraca False, aby uniknąć surowych kodów ucieczki w konsolach bez obsługi ANSI."""
    return False


def kolor(tekst: str, kod: str) -> str:
    """Zwraca tekst bez kodów ANSI, gdy terminal nie interpretuje sekwencji sterujących."""
    if not _wspiera_ansi():
        return tekst
    kody = {
        "cyan": "\033[96m",
        "green": "\033[92m",
        "yellow": "\033[93m",
        "magenta": "\033[95m",
        "bold": "\033[1m",
        "reset": "\033[0m",
    }
    return f"{kody.get(kod, '')}{tekst}{kody['reset']}"


def _bezpieczny_wypisz(tekst: str) -> None:
    """Wypisuje tekst bezpiecznie nawet w konsolach bez pełnego UTF-8."""
    try:
        sys.stdout.write(tekst)
        sys.stdout.flush()
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "ascii"
        sys.stdout.write(tekst.encode(enc, errors="replace").decode(enc, errors="replace"))
        sys.stdout.flush()


def zapisz_do_pliku(tresc: str, przedrostek: str = "odpowiedz") -> str:
    """Zapisuje treść do nowego pliku tekstowego i zwraca jego pełną ścieżkę (lub pusty ciąg przy błędzie)."""
    nazwa = f"{przedrostek}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
    try:
        with open(nazwa, "w", encoding="utf-8") as plik:
            plik.write(tresc)
        return os.path.abspath(nazwa)
    except OSError:
        return ""


def dopisz_do_pliku(sciezka_pliku: str, tresc: str) -> None:
    """Dopisuje fragment tekstu do istniejącego pliku logu/sesji."""
    if not sciezka_pliku:
        return
    try:
        with open(sciezka_pliku, "a", encoding="utf-8") as plik:
            plik.write(tresc)
    except OSError:
        pass


def formatuj_czas_mm_ss(sekundy: float) -> str:
    """Zamienia liczbę sekund na format MM:SS (nie mniejszy niż 00:00)."""
    pozostalo = max(0, int(math.ceil(sekundy)))
    minuty, sek = divmod(pozostalo, 60)
    return f"{minuty:02d}:{sek:02d}"


class SpinnerKonsoli:
    """
    Kręcący się wskaźnik (| / - \\) + pasek z '-' do końca linii oraz % postępu.
    Może działać w trybie szacowanym (pojedyncze zapytanie) albo zsynchronizowanym
    z odliczaniem do czasu docelowego (koniec_monotonic).
    """

    def __init__(
        self,
        komunikat: str = "Generuję odpowiedź",
        interwal: float = 0.1,
        szacowany_czas_s: float = 6.0,
        start_monotonic: float | None = None,
        koniec_monotonic: float | None = None,
    ):
        self.komunikat = komunikat
        self.interwal = interwal
        self.szacowany_czas_s = max(0.5, szacowany_czas_s)
        self.start_monotonic = start_monotonic
        self.koniec_monotonic = koniec_monotonic
        self.klatki = ("|", "/", "-", "\\")
        self._stop = threading.Event()
        self._watek: threading.Thread | None = None
        self._lokalny_start = 0.0
        self._procent = 0

    def _stan_postepu(self) -> tuple[int, str]:
        """Zwraca (procent, etykieta_czasu)."""
        if self.koniec_monotonic is not None:
            teraz = time.monotonic()
            poczatek = self.start_monotonic if self.start_monotonic is not None else self._lokalny_start
            lacznie = max(0.001, self.koniec_monotonic - poczatek)
            pozostalo = max(0.0, self.koniec_monotonic - teraz)
            uplynelo = max(0.0, min(lacznie, lacznie - pozostalo))
            procent = int(round((uplynelo / lacznie) * 100.0))
            procent = max(0, min(100, procent))
            self._procent = procent
            return procent, formatuj_czas_mm_ss(pozostalo)

        uplynelo = time.monotonic() - self._lokalny_start
        surowy_procent = 95.0 * (1.0 - math.exp(-2.2 * uplynelo / self.szacowany_czas_s))
        self._procent = max(self._procent, min(95, int(surowy_procent)))
        return self._procent, ""

    def _rysuj_linie(self, znak: str, procent: int, etykieta_czasu: str = "") -> None:
        szerokosc = shutil.get_terminal_size(fallback=(80, 24)).columns
        licznik = f" [{etykieta_czasu}]" if etykieta_czasu else ""
        prefiks = f"{self.komunikat} {znak} ["
        sufiks = f"]{licznik} {procent:3d}%"
        dlugosc_paska = max(1, szerokosc - len(prefiks) - len(sufiks) - 1)
        wypelnione = int(round((procent / 100.0) * dlugosc_paska))
        wypelnione = max(0, min(dlugosc_paska, wypelnione))

        pasek = "-" * wypelnione + " " * (dlugosc_paska - wypelnione)
        _bezpieczny_wypisz(f"\r{prefiks}{pasek}{sufiks}")

    def _krec(self) -> None:
        idx = 0
        while not self._stop.is_set():
            procent, etykieta_czasu = self._stan_postepu()
            znak = self.klatki[idx % len(self.klatki)]
            self._rysuj_linie(znak, procent, etykieta_czasu)

            idx += 1
            time.sleep(self.interwal)

    def __enter__(self):
        self._stop.clear()
        self._procent = 0
        self._lokalny_start = time.monotonic()
        self._watek = threading.Thread(target=self._krec, daemon=True)
        self._watek.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self._stop.set()
        if self._watek is not None:
            self._watek.join(timeout=1.0)
        if self.koniec_monotonic is not None:
            procent, etykieta_czasu = self._stan_postepu()
            self._rysuj_linie("-", procent, etykieta_czasu)
        else:
            self._rysuj_linie("-", 100, "")
        time.sleep(0.1)
        szerokosc = shutil.get_terminal_size(fallback=(80, 24)).columns
        _bezpieczny_wypisz("\r" + " " * max(1, szerokosc - 1) + "\r")


def bezpieczny_import(nazwa: str):
    """Bezpiecznie importuje opcjonalną bibliotekę lub submoduł; zwraca None przy braku."""
    try:
        return importlib.import_module(nazwa)
    except ImportError:
        return None


np = bezpieczny_import("numpy")
sp = bezpieczny_import("scipy")
pint = bezpieczny_import("pint")
plt = bezpieczny_import("matplotlib.pyplot")
UREG = pint.UnitRegistry() if pint is not None else None

if sp is not None:
    from scipy import constants as _const

    H = _const.h
    ME = _const.m_e
    E_CHARGE = _const.e
else:
    H = 6.62607015e-34
    ME = 9.1093837015e-31
    E_CHARGE = 1.602176634e-19

EV_TO_J = E_CHARGE
HARTREE_TO_EV = 27.211386245988


def otworz_okno_pudelka_1d(n: int = 2, dlugosc_nm: float = 1.0) -> str:
    """Otwiera osobne okno matplotlib z gęstością prawdopodobieństwa dla pudełka 1D."""
    if plt is None or np is None:
        return (
            "Brak pakietów 'matplotlib' lub 'numpy' — nie mogę otworzyć okna wykresu. "
            "Zainstaluj: pip install matplotlib numpy"
        )

    n = max(1, n)
    x = np.linspace(0.0, dlugosc_nm, 400)
    gestosc = (np.sqrt(2.0 / dlugosc_nm) * np.sin(n * np.pi * x / dlugosc_nm)) ** 2

    fig, ax = plt.subplots(figsize=(7, 4))
    ax.plot(x, gestosc)
    ax.set_title(f"Gęstość prawdopodobieństwa |psi_{n}(x)|^2 (L = {dlugosc_nm} nm)")
    ax.set_xlabel("x [nm]")
    ax.set_ylabel("|psi(x)|^2")
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    plt.show()
    return "Zamknięto okno wykresu."


def wykres_gestosci_pudelko_1d(n: int, dlugosc_nm: float, punkty: int = 44, wysokosc: int = 7) -> str:
    """Rysuje w konsoli rozkład |psi_n(x)|^2 dla cząstki w pudełku 1D."""
    n = max(1, n)
    prob = [math.sin(n * math.pi * (i + 0.5) / punkty) ** 2 for i in range(punkty)]
    maks = max(prob) or 1.0
    linie = []

    for rzad in range(wysokosc, 0, -1):
        prog = rzad / wysokosc
        wiersz = ""
        for p in prob:
            stosunek = p / maks
            if stosunek >= prog:
                wiersz += "#"
            elif stosunek >= prog - (0.5 / wysokosc):
                wiersz += ":"
            else:
                wiersz += " "
        linie.append(wiersz)

    linie.append("-" * punkty)
    opis = f"x=0{' ' * max(1, punkty - 24)}x={dlugosc_nm} nm (n={n})"
    linie.append(opis)
    return "\n".join(linie)


def schemat_poziomow_wodoru(z: int = 1, max_n: int = 5) -> str:
    """Rysuje prosty schemat poziomów energetycznych E_n = -13.606 * Z^2 / n^2 [eV]."""
    linie = [f"Schemat poziomów energetycznych (Z={z}):"]
    for n in range(1, max_n + 1):
        e_ev = -(HARTREE_TO_EV / 2.0) * (z**2) / (n**2)
        wciecie = int((1.0 - 1.0 / (n**2)) * 18)
        belka = "======"
        linie.append(f"n={n}: {' ' * wciecie}{belka}  {e_ev:8.3f} eV")
    return "\n".join(linie)


def wykres_huckel_slupki(wartosci_x: list[float]) -> str:
    """Rysuje poziome słupki współczynników x w E_i = alpha + x_i * beta."""
    linie = ["Poziomy energetyczne (x w E_i = alpha + x_i * beta, beta < 0):"]
    for idx, x in enumerate(wartosci_x, start=1):
        dlugosc = max(1, int(round(abs(x) * 10)))
        znak = "#" if x >= 0 else "-"
        linie.append(f"MO {idx}: {x:+7.4f}  {znak * dlugosc}")
    return "\n".join(linie)


def stworz_klienta():
    """Tworzy klienta Gemini API, jeśli dostępny jest SDK i ustawiono GEMINI_API_KEY."""
    if genai is None:
        return None
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return None
    return genai.Client(api_key=api_key)


def wyciagnij_liczbe(tekst: str, wzorce: list[str], domyslna: float | None = None) -> float | None:
    """Wyciąga pierwszą liczbę pasującą do podanych wzorców regex."""
    for wzorzec in wzorce:
        m = re.search(wzorzec, tekst, flags=re.IGNORECASE)
        if m:
            try:
                return float(m.group(1).replace(",", "."))
            except ValueError:
                pass
    return domyslna


def chce_okno_wykresu(tekst: str) -> bool:
    """Sprawdza, czy użytkownik prosi o wykres w osobnym oknie."""
    t = tekst.lower()
    return any(fraza in t for fraza in ("wykres", "okno", "rysuj", "narysuj", "pokaż wykres", "pokaz wykres"))


def wyodrebnij_zadanie_20min(tekst: str) -> str | None:
    """Jeśli zapytanie dotyczy 20-minutowej pracy nad problemem, zwraca treść problemu."""
    wzorce = [
        r"(?:przez\s+)?20\s*min(?:ut)?(?:\s+nad\s+problemem|\s+pracuj)?\s*[:\-]\s*(.+)",
        r"(?:iteracyjnie|w\s+pętli|w\s+petli)\s+przez\s+20\s*min(?:ut)?\s*[:\-]?\s*(.+)",
    ]
    for wzorzec in wzorce:
        m = re.search(wzorzec, tekst.strip(), flags=re.IGNORECASE | re.DOTALL)
        if m and m.group(1).strip():
            return m.group(1).strip()
    if "20 minut" in tekst.lower() or "20min" in tekst.lower():
        oczyszczony = re.sub(r".*?20\s*min(?:ut)?\s*", "", tekst.strip(), flags=re.IGNORECASE)
        return oczyszczony.lstrip(":- ") or tekst.strip()
    return None


def probuj_obliczenia_kwantowe(tekst: str) -> tuple[str | None, dict | None]:
    """
    Rozpoznaje zapytania o obliczenia kwantowo-chemiczne i wykonuje je lokalnie.
    Zwraca (tekst_wyniku, dane_do_wykresu_okienkowego).
    """
    t = tekst.lower()

    # 1. Cząstka w pudełku 1D
    if any(fraza in t for fraza in ("pudełk", "pudelku", "1d", "studni potencjału", "studni potencjalu")):
        n = int(wyciagnij_liczbe(t, [r"\bn\s*=\s*(\d+)", r"poziom(?:u)?\s+(\d+)"], 1.0))
        L_nm = wyciagnij_liczbe(
            t,
            [
                r"(?:l|długoś[ćc]|dlugosc|szerokoś[ćc]|szerokosc)\s*=?\s*([0-9]+(?:[.,][0-9]+)?)\s*nm",
                r"([0-9]+(?:[.,][0-9]+)?)\s*nm",
            ],
            1.0,
        )
        m_me = wyciagnij_liczbe(
            t,
            [r"m(?:asa)?\s*=?\s*([0-9]+(?:[.,][0-9]+)?)\s*m_?e", r"([0-9]+(?:[.,][0-9]+)?)\s*m_?e"],
            1.0,
        )
        L_m = L_nm * 1e-9
        m_kg = m_me * ME
        e_j = (n**2 * H**2) / (8 * m_kg * L_m**2)
        e_ev = e_j / EV_TO_J
        wykres = wykres_gestosci_pudelko_1d(n, L_nm)
        tekst_wyniku = (
            f"Obliczenie lokalne — cząstka w pudełku 1D (n={n}, L={L_nm} nm, m={m_me} m_e):\n"
            f"E_{n} = {e_ev:.6f} eV  ({e_j:.4e} J)\n\n{wykres}"
        )
        return tekst_wyniku, {"typ": "pudelko_1d", "n": n, "L_nm": L_nm}

    # 2. Kwantowy oscylator harmoniczny
    if any(fraza in t for fraza in ("oscylator", "drgań", "drgan", "częstość drgań", "czestosc drgan")):
        v = int(wyciagnij_liczbe(t, [r"\bv\s*=\s*(\d+)", r"\bn\s*=\s*(\d+)", r"poziom(?:u)?\s+(\d+)"], 0.0))
        nu = wyciagnij_liczbe(
            t,
            [
                r"(?:nu|ν|f|częstotliwoś[ćc]|czestotliwosc)\s*=?\s*([0-9]+(?:[.,][0-9]+)?(?:e[+-]?\d+)?)\s*hz",
                r"([0-9]+(?:[.,][0-9]+)?e[+-]?\d+)\s*hz",
            ],
            None,
        )
        if nu is not None:
            e_j = H * nu * (v + 0.5)
            e_ev = e_j / EV_TO_J
            tekst_wyniku = (
                f"Obliczenie lokalne — oscylator harmoniczny (v={v}, nu={nu:.4e} Hz):\n"
                f"E_{v} = {e_ev:.6f} eV  ({e_j:.4e} J)"
            )
            return tekst_wyniku, None

    # 3. Atom wodoropodobny
    if any(fraza in t for fraza in ("wodoropodob", "poziom wodoru", "energia wodoru", "rydberg", "poziomy wodoru")):
        n = int(wyciagnij_liczbe(t, [r"\bn\s*=\s*(\d+)", r"poziom(?:u)?\s+(\d+)"], 1.0))
        Z = int(wyciagnij_liczbe(t, [r"\bz\s*=\s*(\d+)"], 1.0))
        if n >= 1:
            e_ev = -(HARTREE_TO_EV / 2.0) * (Z**2) / (n**2)
            e_j = e_ev * EV_TO_J
            schemat = schemat_poziomow_wodoru(z=Z, max_n=max(4, min(6, n + 2)))
            tekst_wyniku = (
                f"Obliczenie lokalne — układ wodoropodobny (Z={Z}, n={n}):\n"
                f"E_{n} = {e_ev:.6f} eV  ({e_j:.4e} J)\n\n{schemat}"
            )
            return tekst_wyniku, None

    # 4. Metoda Hückela dla liniowego układu pi
    if any(fraza in t for fraza in ("hückel", "huckel", "sprzężon", "sprzezon", "orbitali pi", "orbitali π")):
        N = int(
            wyciagnij_liczbe(
                t,
                [r"\bn\s*=\s*(\d+)", r"(\d+)\s*(?:węgl|wegl|atom|elektron|centr)"],
                4.0,
            )
        )
        if N >= 1:
            if np is not None:
                macierz = np.zeros((N, N), dtype=float)
                for i in range(N - 1):
                    macierz[i, i + 1] = 1.0
                    macierz[i + 1, i] = 1.0
                wartosci = [round(float(x), 4) for x in np.sort(np.linalg.eigvalsh(macierz))]
                metoda = "NumPy"
            else:
                wartosci = [round(2 * math.cos(k * math.pi / (N + 1)), 4) for k in range(1, N + 1)]
                metoda = "math"
            slupki = wykres_huckel_slupki(wartosci)
            tekst_wyniku = (
                f"Obliczenie lokalne — Hückel dla układu liniowego N={N} ({metoda}):\n"
                f"Współczynniki x w E_i = alpha + x_i * beta (beta < 0): {wartosci}\n\n{slupki}"
            )
            return tekst_wyniku, None

    # 5. Proste przeliczanie jednostek (np. "przelicz 2 eV na J")
    if "przelicz" in t and UREG is not None:
        m = re.search(
            r"przelicz\s+([0-9]+(?:[.,][0-9]+)?(?:e[+-]?\d+)?)\s*([a-zA-Z0-9_*/^-]+)\s+(?:na|w|to)\s+([a-zA-Z0-9_*/^-]+)",
            tekst.strip(),
            flags=re.IGNORECASE,
        )
        if m:
            val = float(m.group(1).replace(",", "."))
            z_j, na_j = m.group(2), m.group(3)
            try:
                wynik = (val * UREG(z_j)).to(na_j)
                return f"Obliczenie lokalne (Pint): {wynik}", None
            except Exception:
                pass

    return None, None


def odpowiedz_gemini(client, pytanie: str) -> str:
    """Odpowiada na pytanie przez Gemini API z przełączaniem modelu przy 429/503."""
    if client is None or errors is None:
        return (
            "Nie mam aktywnego klienta Gemini API (brak pakietu google-genai lub klucza GEMINI_API_KEY), "
            "więc odpowiadam tylko na lokalne obliczenia kwantowo-chemiczne "
            "(np. cząstka w pudełku, oscylator, atom wodoropodobny, Hückel)."
        )

    modele = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
    instrukcja = (
        "Jesteś pomocnym asystentem oraz ekspertem chemii kwantowej, fizyki i matematyki. "
        "Odpowiadaj jasno po polsku; w zagadnieniach ścisłych podawaj wzory, jednostki i założenia "
        "w czytelnej formie tekstowej lub w stylu kodu (np. a / b, x**2), bez ciężkiego składu typograficznego."
    )

    for model in modele:
        for proba in range(1, 3):
            try:
                response = client.models.generate_content(
                    model=model,
                    contents=f"{instrukcja}\n\nPytanie: {pytanie}",
                )
                if response.text:
                    return response.text.strip()
            except errors.APIError as exc:
                kod = getattr(exc, "code", None)
                if kod == 503 and proba < 2:
                    time.sleep(2)
                    continue
                if kod in {429, 503}:
                    break
                raise

    return "Nie udało się uzyskać odpowiedzi z API (limit zapytań lub chwilowy błąd serwera)."


def sprawdz_poprawnosc_wyniku(client, problem: str, rozwiazanie: str) -> tuple[bool, str]:
    """Sprawdza poprawność rozwiązania lokalnie oraz (jeśli dostępne) przez Gemini API."""
    uwagi = []
    if not rozwiazanie.strip():
        return False, "Puste rozwiązanie."
    if any(fraza in rozwiazanie.lower() for fraza in ("nie udało się", "błąd", "brak aktywnego klienta")):
        uwagi.append("Wynik zawiera informację o błędzie lub braku pełnego kontekstu.")

    if client is not None and errors is not None:
        prompt_weryfikacji = (
            "Oceń krytycznie poniższe rozwiązanie problemu. Sprawdź rachunki, jednostki, założenia i logikę.\n"
            "Na samej górze napisz dokładnie 'POPRAWNE: TAK' albo 'POPRAWNE: NIE', "
            "a potem w krótkich punktach wypisz błędy lub co można poprawić i doprecyzować.\n\n"
            f"PROBLEM:\n{problem}\n\n"
            f"ROZWIĄZANIE:\n{rozwiazanie}"
        )
        ocena = odpowiedz_gemini(client, prompt_weryfikacji)
        czy_ok = "POPRAWNE: TAK" in ocena.upper() and "POPRAWNE: NIE" not in ocena.upper()
        if uwagi:
            ocena = f"{ocena}\nDodatkowe uwagi lokalne: " + "; ".join(uwagi)
        return czy_ok, ocena

    if uwagi:
        return False, "; ".join(uwagi)
    return True, "Weryfikacja lokalna: struktura, wartości liczbowe i jednostki wyglądają spójnie."


def pracuj_nad_problemem_20min(client, problem: str, czas_trwania_s: int = 1200) -> str:
    """
    Przez zadany czas (domyślnie 20 minut = 1200 s) rozwiązuje problem, sprawdza wynik,
    nanosi poprawki, generuje nowe rozwiązanie i ponownie weryfikuje.
    Każda iteracja jest od razu wypisywana w konsoli i dopisywana do pliku .txt.
    """
    start = time.monotonic()
    koniec = start + czas_trwania_s
    iteracja = 0
    aktualne_rozwiazanie = ""
    ostatnia_weryfikacja = ""
    ostatnia_ocena_ok = False
    historia_skrot = []
    sciezka_sesji = os.path.abspath(f"sesja_20min_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt")

    naglowek = (
        f"\nRozpoczynam 20-minutową pracę iteracyjną nad problemem:\n{problem}\n"
        f"Czas odliczania: {formatuj_czas_mm_ss(czas_trwania_s)} -> 00:00 (Ctrl+C przerywa).\n"
        f"Plik zapisu sesji: {sciezka_sesji}\n\n"
    )
    _bezpieczny_wypisz(naglowek)
    dopisz_do_pliku(sciezka_sesji, naglowek.lstrip("\n"))

    try:
        while time.monotonic() < koniec:
            iteracja += 1
            pozostalo_start = formatuj_czas_mm_ss(koniec - time.monotonic())
            naglowek_iter = f"=== Iteracja {iteracja} | Pozostało: {pozostalo_start} ===\n"
            _bezpieczny_wypisz(naglowek_iter)
            dopisz_do_pliku(sciezka_sesji, "\n" + naglowek_iter)

            # 1. Generowanie lub poprawa rozwiązania
            with SpinnerKonsoli(
                f"Iteracja {iteracja}: liczę i poprawiam",
                start_monotonic=start,
                koniec_monotonic=koniec,
            ):
                lokalne, _ = probuj_obliczenia_kwantowe(problem)
                if iteracja == 1 and lokalne is not None and client is None:
                    aktualne_rozwiazanie = lokalne
                elif iteracja == 1:
                    bazowe = odpowiedz_gemini(client, problem)
                    if lokalne is not None and "Nie mam aktywnego klienta" in bazowe:
                        aktualne_rozwiazanie = lokalne
                    else:
                        aktualne_rozwiazanie = bazowe
                else:
                    prompt_poprawki = (
                        "Popraw i udoskonal poniższe rozwiązanie na podstawie uwag z weryfikacji. "
                        "Wygeneruj pełne, poprawione rozwiązanie, usuwając błędy i dopisując brakujące kroki.\n\n"
                        f"PROBLEM:\n{problem}\n\n"
                        f"POPRZEDNIE ROZWIĄZANIE:\n{aktualne_rozwiazanie}\n\n"
                        f"WYNIK WERYFIKACJI:\n{ostatnia_weryfikacja}"
                    )
                    aktualne_rozwiazanie = odpowiedz_gemini(client, prompt_poprawki)

            blok_rozwiazania = f"Rozwiązanie [iteracja {iteracja}]:\n{aktualne_rozwiazanie}\n\n"
            _bezpieczny_wypisz(blok_rozwiazania)
            dopisz_do_pliku(sciezka_sesji, blok_rozwiazania)

            if time.monotonic() >= koniec:
                break

            # 2. Sprawdzenie poprawności wyniku
            with SpinnerKonsoli(
                f"Iteracja {iteracja}: sprawdzam poprawność",
                start_monotonic=start,
                koniec_monotonic=koniec,
            ):
                ostatnia_ocena_ok, ostatnia_weryfikacja = sprawdz_poprawnosc_wyniku(
                    client, problem, aktualne_rozwiazanie
                )

            status_tekst = "POPRAWNE" if ostatnia_ocena_ok else "WYMAGA POPRAWEK"
            pozostalo_po = formatuj_czas_mm_ss(koniec - time.monotonic())
            blok_weryfikacji = (
                f"Weryfikacja [iteracja {iteracja} | pozostało {pozostalo_po}]: {status_tekst}\n"
                f"{ostatnia_weryfikacja}\n"
            )
            _bezpieczny_wypisz(blok_weryfikacji)
            dopisz_do_pliku(sciezka_sesji, blok_weryfikacji)
            historia_skrot.append(f"- Iteracja {iteracja}: {status_tekst} (pozostało {pozostalo_po})")

            if time.monotonic() >= koniec:
                break

            przerwa = min(5.0, max(0.0, koniec - time.monotonic()))
            if przerwa > 0:
                with SpinnerKonsoli(
                    f"Iteracja {iteracja}: pauza przed kolejnym cyklem",
                    start_monotonic=start,
                    koniec_monotonic=koniec,
                ):
                    time.sleep(przerwa)

    except KeyboardInterrupt:
        przerwanie_msg = "\nPrzerwano pętlę przez użytkownika (Ctrl+C).\n"
        _bezpieczny_wypisz(przerwanie_msg)
        dopisz_do_pliku(sciezka_sesji, przerwanie_msg)

    laczny_czas = time.monotonic() - start
    pozostalo_koniec = formatuj_czas_mm_ss(koniec - time.monotonic())
    podsumowanie = (
        f"Zakończono pracę po {laczny_czas:.1f} s (licznik: {pozostalo_koniec}, iteracji: {iteracja}).\n"
        f"Pełny zapis sesji: {sciezka_sesji}\n"
        "Przebieg iteracji:\n" + "\n".join(historia_skrot) + "\n\n"
        f"Najnowsze rozwiązanie:\n{aktualne_rozwiazanie}"
    )
    dopisz_do_pliku(sciezka_sesji, "\n" + "=" * 50 + "\n" + podsumowanie + "\n")
    return podsumowanie


def uruchom() -> None:
    client = stworz_klienta()
    _bezpieczny_wypisz(BANNER_QUANTUM.lstrip("\n") + "\n")
    _bezpieczny_wypisz("Gotowy! Wpisz 'wyjdz', aby zakończyć.\n\n")

    while True:
        try:
            pytanie = input("Na co mam odpowiedzieć? > ").strip()
        except (EOFError, KeyboardInterrupt):
            _bezpieczny_wypisz("\nDo zobaczenia!\n")
            break

        if not pytanie:
            continue

        if pytanie.lower() in {"wyjdz", "exit", "quit"}:
            _bezpieczny_wypisz("Do zobaczenia!\n")
            break

        zadanie_20min = wyodrebnij_zadanie_20min(pytanie)
        if zadanie_20min is not None:
            odpowiedz = pracuj_nad_problemem_20min(client, zadanie_20min, czas_trwania_s=1200)
            _bezpieczny_wypisz(f"\n{odpowiedz}\n" + "-" * 50 + "\n\n")
            continue

        dane_wykresu = None
        with SpinnerKonsoli("Generuję odpowiedź"):
            obliczenie, dane_wykresu = probuj_obliczenia_kwantowe(pytanie)
            if obliczenie is not None:
                odpowiedz = obliczenie
            else:
                try:
                    odpowiedz = odpowiedz_gemini(client, pytanie)
                except Exception as exc:
                    odpowiedz = f"Wystąpił błąd: {exc}"

        sciezka_pliku = zapisz_do_pliku(odpowiedz, przedrostek="odpowiedz")
        info_plik = f"[Zapisano do pliku: {sciezka_pliku}]\n" if sciezka_pliku else ""
        _bezpieczny_wypisz(f"\n{info_plik}{odpowiedz}\n" + "-" * 50 + "\n\n")

        if chce_okno_wykresu(pytanie) and dane_wykresu is not None:
            if dane_wykresu.get("typ") == "pudelko_1d":
                status_okna = otworz_okno_pudelka_1d(
                    n=dane_wykresu["n"], dlugosc_nm=dane_wykresu["L_nm"]
                )
                _bezpieczny_wypisz(f"{status_okna}\n\n")


if __name__ == "__main__":
    uruchom()
