# Quantum CLI Agent (`quantus.py`)

Rozbudowany asystent wiersza poleceń (CLI) w języku Python, zaprojektowany do obliczeń kwantowo-chemicznych, przeliczania jednostek fizykochemicznych, wizualizacji danych w konsoli oraz w oknach `matplotlib`, automatycznego zapisu wyników do plików tekstowych oraz 20-minutowej iteracyjnej pracy i samokontroli przy wsparciu Gemini API.

## Architektura i główne możliwości

### 1. Lokalne moduły obliczeń kwantowo-chemicznych
Program realizuje kluczowe obliczenia bezpośrednio w Pythonie, co pozwala korzystać z nich szybko i bez zbędnych opóźnień:
* **Cząstka w jednowymiarowym pudełku potencjału (1D):** wyznacza energie dozwolonych poziomów $E_n$ w elektronowoltach (`eV`) oraz dżulach (`J`) na podstawie numeru poziomu kwantowego $n$, szerokości studni $L$ (w nanometrach) oraz masy cząstki (wyrażonej jako wielokrotność masy elektronu $m_e$).
* **Kwantowy oscylator harmoniczny:** oblicza energie poziomów oscylacyjnych $E_v = h \nu (v + 1/2)$ w `eV` oraz `J` dla zadanej liczby kwantowej $v$ oraz częstości drgań $\nu$ (w `Hz`).
* **Układy wodoropodobne:** wyznacza energie poziomów elektronowych dla zadanej liczby kwantowej $n$ oraz liczby atomowej $Z$.
* **Metoda Hückela dla liniowych układów sprzężonych $\pi$:** oblicza bezwymiarowe współczynniki energetyczne dla układu o zadanej liczbie centrów/atomów $N$ (we wzorze $E_i = \alpha + x_i \beta$), z wykorzystaniem obliczeń macierzowych (`NumPy`) lub wariantu analitycznego w module `math`.

### 2. Przeliczanie jednostek fizycznych i chemicznych
* Obsługuje szybkie konwersje jednostek (np. energii, długości, częstości czy jednostek atomowych/chemicznych) za pomocą biblioteki `pint`, ułatwiając pracę z wynikami w różnych konwencjach.

### 3. Wizualizacje w konsoli oraz w oknach `matplotlib`
* **Podgląd tekstowy w terminalu:** generuje czytelne wykresy i schematy bezpośrednio w konsoli (m.in. rozkład gęstości prawdopodobieństwa $|\psi_n(x)|^2$ dla cząstki w pudełku 1D, schematy poziomów energetycznych dla układów wodoropodobnych oraz wykresy poziomów orbitali molekularnych z metody Hückela).
* **Interaktywne wykresy graficzne:** dla wybranych zapytań (np. dotyczących pudełka 1D z prośbą o wykres/rysowanie) otwiera okno `matplotlib` z dokładniejszym wykresem.
* **Informacja o stanie pracy (`SpinnerKonsoli`):** wyświetla wskaźnik postępu w konsoli podczas oczekiwania na odpowiedź lub operacje w tle.

### 4. Automatyczny zapis wyników do plików `.txt`
* Każda odpowiedź oraz przebieg sesji może być zapisywany w bieżącym katalogu roboczym do plików `.txt` (np. pojedyncze odpowiedzi oraz pełne logi z dłuższych sesji), dzięki czemu wyniki nie giną po przewinięciu bufora terminala.

### 5. 20-minutowy tryb iteracyjnej pracy z Gemini API
* Uruchamiany dedykowaną frazą (np. `przez 20 minut:` lub `20 min:`) wprowadza asystenta w pętlę ciągłego rozwijania, weryfikacji oraz poprawiania rozwiązania nad trudniejszym zagadnieniem.
* Łączy generowanie odpowiedzi przez Gemini API z krytyczną oceną poprawności, jednostek i założeń, rejestrując kolejne iteracje i pozwalając przerwać proces w dowolnym momencie skrótem `Ctrl+C`.

### 6. Bezpieczeństwo i odporność środowiska
* **Brak kluczy API w kodzie źródłowym:** klucz `GEMINI_API_KEY` jest pobierany wyłącznie ze zmiennej środowiskowej (`os.environ.get("GEMINI_API_KEY")`).
* **Praca w różnych terminalach:** uwzględnia ograniczenia konsoli (m.in. w systemie Windows) oraz obsługuje awaryjne/zapasowe ścieżki działania, gdy brakuje części opcjonalnych bibliotek lub wystąpi chwilowy błąd API.

## Wymagania i instalacja

Zalecany jest Python 3.10+. Aby skorzystać z pełnego zestawu funkcji, zainstaluj wymagane pakiety:

```bash
pip install google-genai numpy scipy matplotlib pint
