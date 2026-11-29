# NSI_P1-DK-DD - Projekt NSI, Zespol D

Sklad zespolu: Dawid Kulig, Dawid Doktor
Zespol: D

Projekt z przedmiotu **Niezawodnosc systemow informatycznych** (Semestr 7).
System testowany (SUT): `BankSystem` z `NSI1.py` - obsluga kont, wplat, wyplat,
przelewow wewnetrznych i zewnetrznych, odsetek, limitow i wyciagow.

## Bloki projektowe

| Blok | Pliki | Zakres |
|------|-------|--------|
| P1 | `NSI1.py` | SUT, testy eksploracyjne, logger `awarie.jsonl`, wskazniki MTTF |
| P2 | `NSI2.py` | testy jednostkowe (pytest), pokrycie kodu |
| P3 | testy mutacyjne (pytest-gremlins), raport z testow mutacyjnych |
| P4 | `NSI5.py`, `NSI6.py` | pomiary wspolbieznosci, radon/pylint/flake8, `wyniki_statyczne.txt` |
| P5 | `NSI7.py`, `test_NSI7.py`, `run_all.py`, CI | automatyzacja, wzorce odpornosci, modele wzrostu niezawodnosci |

`conftest.py`, `pytest.ini`, `requirements.txt`, `.flake8` i `.gitignore`
spinaja calosc w jeden powtarzalny proces.

## Wymagania i instalacja

```powershell
python -m pip install -r requirements.txt
```

Projekt jest rozwijany i uruchamiany pod Pythonem 3.11+ (testy mutacyjne
`pytest-gremlins` wymagaja co najmniej 3.11).

## Uruchamianie

```powershell
python run_all.py            # caly projekt: testy + P4 + P5
python -m pytest             # komplet testow P2 + P3 + P5 (patrz pytest.ini)
python NSI7.py               # wzorce odpornosci + modele wzrostu niezawodnosci
python generuj_usterki_historyczne.py   # (opcjonalnie) odtworzenie danych P5
```

## Blok P5 - co zostalo zrobione

### 1. Wzorce odpornosci (`NSI7.py`)
- `PolitykaPonawiania` + dekorator `ponawiaj` - retry z backoffem wykladniczym,
  limitem opoznienia i opcjonalnym jitterem; ponawiane sa tylko wyjatki
  z listy `wyjatki` (domyslnie `ProcesorNiedostepny`).
- `CircuitBreaker` - stany `zamkniety` / `otwarty` / `polotwarty`, prog awarii,
  czas otwarcia, licznik odrzucen; bledy biznesowe (`ValueError`) nie otwieraja
  bezpiecznika, bo nie sa awaria zaleznosci.
- `przelew_zewnetrzny_odporny` - warstwa nad SUT (SUT pozostaje niezmieniony):
  bezpiecznik -> ponawianie -> `BankSystem.przelew_zewnetrzny`.
  Idempotencja: SUT ksieguje saldo dopiero po odpowiedzi procesora, wiec
  ponowienie proby nie dubluje obciazenia.
- `uruchom_strategie` - porownanie strategii `naiwny` / `retry` /
  `retry+breaker` przy awaryjnosci procesora 30% (stale ziarno generatora).

### 2. Modele wzrostu niezawodnosci (`NSI7.py`)
- **Jelinski-Moranda**: `lambda_i = phi*(N-i+1)`, MLE z przeszukiwaniem po
  calkowitym `N` i domknieta formula na `phi` (bez zewnetrznych optymalizatorow).
- **Goel-Okumoto (NHPP)**: `mu(t) = a*(1-exp(-b*t))`, maksymalizacja funkcji
  profilu po `b` (siatka logarytmiczna + metoda zlotej proporcji).
- Wejscie: `usterki_historyczne.csv` (sekcja 9 dokumentacji SUT).
- Wyjscie: `wyniki_p5.txt` oraz `wykresy/modele_wzrostu_niezawodnosci.png`.

> **Uwaga:** plik `usterki_historyczne.csv` dolaczony do repozytorium jest
> **syntetyczny** - zostal wygenerowany przez `generuj_usterki_historyczne.py`
> z modelu Goela-Okumoto (`a = 120`, `b = 0.02 1/h`, horyzont 260 h).
> Po otrzymaniu dziennika eksploatacji od prowadzacego wystarczy podmienic plik
> (format kolumn pozostaje bez zmian) i ponownie uruchomic `python NSI7.py`.

### 3. Automatyzacja
- `pytest.ini` - jeden zestaw testpaths dla blokow P2, P3 i P5.
- `run_all.py` - sekwencyjne uruchomienie testow, pomiarow P4 i analizy P5
  z kodem wyjscia roznym od zera w razie niepowodzenia.
- `.github/workflows/ci.yml` - GitHub Actions: macierz Python 3.11/3.13,
  instalacja z `requirements.txt`, `pytest --cov=NSI1`, radon, pylint (prog 7.0),
  flake8, generowanie danych P5 i publikacja artefaktow (`htmlcov`, `wyniki_p5.txt`,
  `wykresy/`).

## Struktura testow P5

`test_NSI7.py` weryfikuje:
- retry: sukces po 3. probie, wyczerpanie prob, wzrost backoffu, brak ponawiania
  bledow biznesowych, `TypeError` dla zlego typu kwoty,
- bezpiecznik: otwarcie po progu, odrzucanie bez wywolania procesora, przejscie
  `otwarty -> polotwarty -> zamkniety`, ignorowanie bledow biznesowych,
- modele: odtworzenie znanych parametrow `N`, `phi`, `a`, `b` na danych
  symulowanych oraz walidacje danych wejsciowych,
- pomocniki: cyfra kontrolna numeru konta, bilans transakcji w strategiach.
