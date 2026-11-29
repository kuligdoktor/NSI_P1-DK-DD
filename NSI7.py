"""
Blok P5: automatyzacja testow, modele wzrostu niezawodnosci i wzorce odpornosci.
Wariant: Zespol D (SUT z NSI1.py)
Semestr 7, rok akademicki 2026/2027
Przedmiot: Niezawodnosc systemow informatycznych

ZAKRES MODULU (zapowiedz bloku P5 w NSI_Proj06 oraz sekcje 7 i 9 dokumentacji SUT):
1. Wzorce odpornosci nad SUT:
   - ponawianie (retry) z backoffem wykladniczym,
   - bezpiecznik (circuit breaker) dla przelewu zewnetrznego, ktory zgodnie
     z dokumentacja SUT jest celowo zawodny i sam nie ponawia prob.
2. Modele wzrostu niezawodnosci:
   - Jelinski-Moranda (model skonczonej liczby usterek),
   - Goel-Okumoto (niejednorodny proces Poissona),
   dopasowane do danych z pliku usterki_historyczne.csv (sekcja 9 dokumentacji).
3. Raport pomiarow zapisywany do wyniki_p5.txt oraz wykresy do katalogu wykresy/.

MODUL NIE MODYFIKUJE SUT. Mechanizmy odpornosci sa warstwa nalozona na
BankSystem, tak jak przewiduje to dokumentacja ("Zaprojektowanie mechanizmu
odpornego na te niedostepnosc ... jest czescia zadan projektowych").
"""

import functools
import math
import os
import random
import time
from dataclasses import dataclass
from decimal import Decimal

import numpy as np
import pandas as pd

from NSI1 import BankSystem, ProcesorNiedostepny, ZewnetrznyProcesor

# Pliki wejsciowe i wyjsciowe modulu
PLIK_USTEREK = "usterki_historyczne.csv"
PLIK_WYNIKOW = "wyniki_p5.txt"
KATALOG_WYKRESOW = "wykresy"
PLIK_WYKRESU = "modele_wzrostu_niezawodnosci.png"


# =====================================================================
# POMOCNIKI WSPOLNE (numer konta zgodny z algorytmem cyfry kontrolnej)
# =====================================================================

def numer_konta(pierwsze_dziewiec):
    """
    Buduje poprawny numer konta z dziewieciu podanych cyfr.

    Zgodnie z sekcja 3 dokumentacji SUT dziesiata cyfra jest suma
    pierwszych dziewieciu cyfr modulo 10. Funkcja ulatwia generowanie
    poprawnych numerow testowych zamiast zgadywania ich metoda prob i bledow.
    """
    tekst = str(pierwsze_dziewiec)
    if len(tekst) != 9 or not tekst.isdigit():
        raise ValueError("Numer konta wymaga dokladnie 9 cyfr")
    suma_kontrolna = sum(int(cyfra) for cyfra in tekst) % 10
    return f"{tekst}{suma_kontrolna}"


# =====================================================================
# WZORZEC 1: PONAWIANIE (RETRY Z BACKOFFEM WYKLADNICZYM)
# =====================================================================

@dataclass(frozen=True)
class PolitykaPonawiania:
    """
    Parametry polityki ponawiania.

    proby                  - laczna liczba prob (pierwsza proba + powtorki),
    bazowe_opoznienie_s    - opoznienie przed pierwsza powtorka,
    mnoznik_backoffu       - mnoznik opoznienia po kazdej kolejnej probie,
    maksymalne_opoznienie_s- gorny limit pojedynczego opoznienia,
    jitter                 - wzgledne rozproszenie opoznienia (0..1),
    wyjatki                - wyjatki kwalifikujace sie do ponowienia.
    """

    proby: int = 3
    bazowe_opoznienie_s: float = 0.01
    mnoznik_backoffu: float = 2.0
    maksymalne_opoznienie_s: float = 1.0
    jitter: float = 0.0
    wyjatki: tuple = (ProcesorNiedostepny,)

    def __post_init__(self):
        if self.proby < 1:
            raise ValueError("Liczba prob musi byc co najmniej 1")
        if self.bazowe_opoznienie_s < 0:
            raise ValueError("Bazowe opoznienie nie moze byc ujemne")
        if self.mnoznik_backoffu < 1:
            raise ValueError("Mnoznik backoffu musi byc co najmniej 1")
        if not 0.0 <= self.jitter < 1.0:
            raise ValueError("Jitter musi byc z przedzialu [0, 1)")

    def opoznienie(self, numer_proby, generator_losowy=None):
        """
        Opoznienie przed kolejna proba (numer_proby liczony od 1).

        Backoff jest wykladniczy i ograniczony od gory, opcjonalnie
        rozproszony losowo, aby wiele klientow nie ponawialo w tej samej chwili.
        """
        wartosc = self.bazowe_opoznienie_s * (self.mnoznik_backoffu ** (numer_proby - 1))
        wartosc = min(wartosc, self.maksymalne_opoznienie_s)
        if self.jitter and generator_losowy is not None:
            odchylenie = wartosc * self.jitter
            wartosc += generator_losowy.uniform(-odchylenie, odchylenie)
        return max(wartosc, 0.0)


def ponawiaj(polityka=None, zegar=time.sleep, generator_losowy=None):
    """
    Dekorator ponawiajacy wywolanie funkcji zgodnie z PolitykaPonawiania.

    Po wyczerpaniu wszystkich prob propagowany jest ostatni wyjatek, dzieki
    czemu mechanizm nie "polyka" awarii. Parametr zegar pozwala wstrzyknac
    wlasna funkcje opoznienia w testach (brak rzeczywistego czekania),
    a generator_losowy - powtarzalny jitter.
    """
    polityka = polityka or PolitykaPonawiania()
    if not callable(zegar):
        raise TypeError("Parametr zegar musi byc funkcja wywolywalna")

    def dekorator(funkcja):
        @functools.wraps(funkcja)
        def wrapper(*args, **kwargs):
            ostatni_blad = None
            for numer_proby in range(1, polityka.proby + 1):
                try:
                    return funkcja(*args, **kwargs)
                except polityka.wyjatki as blad:  # pylint: disable=catching-non-exception
                    ostatni_blad = blad
                    if numer_proby == polityka.proby:
                        break
                    zegar(polityka.opoznienie(numer_proby, generator_losowy))
            raise ostatni_blad

        wrapper.polityka = polityka
        return wrapper

    return dekorator


# =====================================================================
# WZORZEC 2: BEZPIECZNIK (CIRCUIT BREAKER)
# =====================================================================

class ObwodOtwarty(Exception):
    """Zadanie odrzucone przez bezpiecznik - zasob chroniony jest niedostepny."""


class CircuitBreaker:
    """
    Bezpiecznik chroniacy wolany zasob (ZewnetrznyProcesor) przed lawina zadan.

    Stany:
      zamkniety  - zadania przechodza, liczone sa kolejne bledy,
      otwarty    - zadania sa natychmiast odrzucane (ObwodOtwarty),
      polotwarty - po czasie otwarcia przepuszczana jest jedna proba;
                   sukces zamyka obwod, blad otwiera go ponownie.

    Liczone sa tylko wyjatki z listy `wyjatki` (domyslnie awarie procesora).
    Bledy biznesowe (np. ValueError dla przekroczonego limitu) nie sa awaria
    zaleznosci i nie wplywaja na stan bezpiecznika.
    """

    STAN_ZAMKNIETY = "zamkniety"
    STAN_OTWARTY = "otwarty"
    STAN_POLOTWARTY = "polotwarty"

    def __init__(self, prog_bledow=3, czas_otwarcia_s=5.0,
                 wyjatki=(ProcesorNiedostepny,), zegar=time.monotonic):
        if prog_bledow < 1:
            raise ValueError("Prog bledow musi byc co najmniej 1")
        if czas_otwarcia_s < 0:
            raise ValueError("Czas otwarcia nie moze byc ujemny")
        if not callable(zegar):
            raise TypeError("Parametr zegar musi byc funkcja wywolywalna")
        self.prog_bledow = prog_bledow
        self.czas_otwarcia_s = czas_otwarcia_s
        self.wyjatki = tuple(wyjatki)
        self._zegar = zegar
        self._stan = self.STAN_ZAMKNIETY
        self._liczba_bledow = 0
        self._czas_otwarcia = None
        # Liczniki diagnostyczne (wykorzystywane w raporcie P5)
        self.liczba_sukcesow = 0
        self.liczba_awarii = 0
        self.liczba_odrzucen = 0

    @property
    def stan(self):
        """Biezacy stan bezpiecznika (z uwzglednieniem uplywu czasu otwarcia)."""
        self._odswiez_stan()
        return self._stan

    @property
    def liczba_bledow_z_rzedu(self):
        """Liczba awarii zliczonych od ostatniego sukcesu."""
        return self._liczba_bledow

    def _odswiez_stan(self):
        if self._stan == self.STAN_OTWARTY and self._czas_otwarcia is not None:
            if self._zegar() - self._czas_otwarcia >= self.czas_otwarcia_s:
                self._stan = self.STAN_POLOTWARTY

    def _otworz(self):
        self._stan = self.STAN_OTWARTY
        self._czas_otwarcia = self._zegar()

    def _zamknij(self):
        self._stan = self.STAN_ZAMKNIETY
        self._liczba_bledow = 0
        self._czas_otwarcia = None

    def wywolaj(self, funkcja, *args, **kwargs):
        """Wywoluje funkcje przez bezpiecznik."""
        self._odswiez_stan()
        if self._stan == self.STAN_OTWARTY:
            self.liczba_odrzucen += 1
            raise ObwodOtwarty(
                "Bezpiecznik otwarty - odrzucono zadanie "
                f"(lacznie odrzuconych: {self.liczba_odrzucen})"
            )
        try:
            wynik = funkcja(*args, **kwargs)
        except self.wyjatki:
            self._liczba_bledow += 1
            self.liczba_awarii += 1
            if self._stan == self.STAN_POLOTWARTY or self._liczba_bledow >= self.prog_bledow:
                self._otworz()
            raise
        self.liczba_sukcesow += 1
        self._zamknij()
        return wynik


# =====================================================================
# PRZELEW ZEWNETRZNY ODPORNY NA AWARIE PROCESORA
# =====================================================================

def przelew_zewnetrzny_odporny(bank, numer_z, numer_docelowy, kwota,
                               polityka=None, breaker=None, procesor=None,
                               zegar=time.sleep, generator_losowy=None):
    """
    Przelew zewnetrzny z ponawianiem i opcjonalnym bezpiecznikiem.

    Kolejnosc warstw: bezpiecznik -> ponawianie -> BankSystem.przelew_zewnetrzny.
    Bezpiecznik liczy wiec nieudane transakcje (po wyczerpaniu prob), a nie
    pojedyncze proby, co chroni procesor przed lawina ponowien.

    Idempotencja: BankSystem ksieguje obciazenie salda dopiero po odpowiedzi
    procesora "zaksiegowano", wiec ponowienie proby nie dubluje obciazenia.
    """
    polityka = polityka or PolitykaPonawiania()
    if not isinstance(kwota, (int, float, Decimal)):
        raise TypeError(f"Kwota musi byc liczba, otrzymano {type(kwota).__name__}")
    kwota_dec = Decimal(str(kwota))
    if kwota_dec <= 0:
        raise ValueError("Kwota musi byc dodatnia")

    @ponawiaj(polityka=polityka, zegar=zegar, generator_losowy=generator_losowy)
    def _pojedyncza_proba():
        return bank.przelew_zewnetrzny(numer_z, numer_docelowy, kwota_dec,
                                       procesor=procesor)

    if breaker is None:
        return _pojedyncza_proba()
    return breaker.wywolaj(_pojedyncza_proba)


# =====================================================================
# POMIARY SKUTECZNOSCI WZORCOW ODPORNOSCI
# =====================================================================

@dataclass
class WynikStrategii:
    """Zbiorcze wyniki jednej strategii obslugi przelewu zewnetrznego."""

    nazwa: str
    sukcesy: int = 0
    porazki: int = 0
    odrzucone: int = 0
    wywolania_procesora: int = 0
    czas_s: float = 0.0

    @property
    def liczba_transakcji(self):
        """Laczna liczba transakcji w zestawieniu (sukcesy + porazki + odrzucone)."""
        return self.sukcesy + self.porazki + self.odrzucone

    @property
    def skutecznosc_proc(self):
        """Odsetek transakcji zakonczonych sukcesem."""
        if self.liczba_transakcji == 0:
            return 0.0
        return 100.0 * self.sukcesy / self.liczba_transakcji


def uruchom_strategie(tryb, liczba_transakcji=60, ziarno=2026,
                      prawdopodobienstwo_awarii=0.3):
    """
    Uruchamia serie przelewow zewnetrznych w wybranym trybie.

    tryb: "naiwny" (bez zabezpieczen), "retry" (tylko ponawianie),
          "retry+breaker" (ponawianie + bezpiecznik).
    Kwota 1 PLN i 60 transakcji miesci sie w limicie dziennym (5000 PLN),
    wiec zadne zadanie nie konczy sie bledem biznesowym.
    """
    if tryb not in ("naiwny", "retry", "retry+breaker"):
        raise ValueError(f"Nieznany tryb strategii: {tryb}")

    kwota = Decimal("1")
    bank = BankSystem()
    numer = numer_konta("123456789")
    bank.utworz_konto(numer, "Zrodlo", kwota * liczba_transakcji + Decimal("100"))

    procesor = ZewnetrznyProcesor(prawdopodobienstwo_awarii=prawdopodobienstwo_awarii,
                                  generator=random.Random(ziarno))
    polityka = PolitykaPonawiania(proby=3, bazowe_opoznienie_s=0.001,
                                  mnoznik_backoffu=2.0, maksymalne_opoznienie_s=0.01)
    breaker = None
    if tryb == "retry+breaker":
        breaker = CircuitBreaker(prog_bledow=3, czas_otwarcia_s=0.05)

    wynik = WynikStrategii(nazwa=tryb)
    start = time.perf_counter()
    for _ in range(liczba_transakcji):
        try:
            if tryb == "naiwny":
                bank.przelew_zewnetrzny(numer, "PL12345678", kwota, procesor=procesor)
            else:
                przelew_zewnetrzny_odporny(bank, numer, "PL12345678", kwota,
                                           polityka=polityka, breaker=breaker,
                                           procesor=procesor)
            wynik.sukcesy += 1
        except ObwodOtwarty:
            wynik.odrzucone += 1
        except ProcesorNiedostepny:
            wynik.porazki += 1
    wynik.czas_s = time.perf_counter() - start
    wynik.wywolania_procesora = procesor.licznik_wywolan
    return wynik


# =====================================================================
# MODELE WZROSTU NIEZAWODNOSCI (DANE: usterki_historyczne.csv)
# =====================================================================

def wczytaj_usterki(sciezka=PLIK_USTEREK):
    """
    Wczytuje historie usterek i zwraca ramke danych posortowana po czasie.

    Wymagane kolumny (sekcja 9 dokumentacji SUT): nr_usterki, czas_wykrycia_h,
    modul, dotkliwosc. Funkcja waliduje schemat, aby bledy w danych nie
    przenosily sie po cichu do estymacji modeli.
    """
    if not os.path.exists(sciezka):
        raise FileNotFoundError(f"Nie znaleziono pliku z historia usterek: {sciezka}")
    ramka = pd.read_csv(sciezka)
    wymagane = {"nr_usterki", "czas_wykrycia_h", "modul", "dotkliwosc"}
    brakujace = wymagane.difference(ramka.columns)
    if brakujace:
        raise ValueError(f"Plik {sciezka} nie zawiera kolumn: {sorted(brakujace)}")
    if ramka.empty:
        raise ValueError(f"Plik {sciezka} nie zawiera zadnych wierszy")
    if ramka["czas_wykrycia_h"].isna().any():
        raise ValueError("Kolumna czas_wykrycia_h zawiera braki danych")
    if (ramka["czas_wykrycia_h"] < 0).any():
        raise ValueError("Czasy wykrycia usterek nie moga byc ujemne")
    return ramka.sort_values("czas_wykrycia_h").reset_index(drop=True)


def czasy_awarii(ramka):
    """Zwraca posortowana tablice czasow wykrycia usterek w godzinach."""
    return np.sort(ramka["czas_wykrycia_h"].to_numpy(dtype=float))


def dopasuj_jelinski_moranda(czasy):
    """
    Estymacja MLE modelu Jelinskiego-Morandy.

    Model zaklada skonczona liczbe usterek N i stala intensywnosc na usterke:
        lambda_i = phi * (N - i + 1)
    gdzie i oznacza numer kolejnej awarii. Log-wiarygodnosc dla przedzialow
    miedzyawaryjnych delta_i:
        ln L(N, phi) = sum ln(phi*(N-i+1)) - phi * sum((N-i+1)*delta_i)
    Dla ustalonego N estymator phi ma postac domknieta:
        phi = n / sum((N-i+1)*delta_i)
    dzieki czemu wystarczy jednowymiarowe przeszukiwanie po calkowitym N >= n
    (bez zewnetrznych bibliotek optymalizacyjnych).
    """
    tablica = np.sort(np.asarray(czasy, dtype=float))
    liczba = tablica.size
    if liczba < 2:
        raise ValueError("Model Jelinskiego-Morandy wymaga co najmniej 2 awarii")
    if np.any(np.diff(tablica) <= 0):
        raise ValueError("Czasy awarii musza byc unikalne")
    if tablica[0] < 0:
        raise ValueError("Czasy awarii nie moga byc ujemne")

    delty = np.diff(np.concatenate(([0.0], tablica)))
    indeksy = np.arange(liczba)

    def logwiarygodnosc(liczba_usterek):
        wspolczynniki = liczba_usterek - indeksy
        if wspolczynniki[-1] <= 0:
            return -np.inf
        mianownik = float(np.sum(wspolczynniki * delty))
        if mianownik <= 0.0:
            return -np.inf
        phi = liczba / mianownik
        return float(np.sum(np.log(phi * wspolczynniki)) - phi * mianownik)

    najlepsza_liczba = liczba
    najlepsza_wartosc = logwiarygodnosc(liczba)
    spadki = 0
    for kandydat in range(liczba + 1, max(50 * liczba, liczba + 1000) + 1):
        wartosc = logwiarygodnosc(kandydat)
        if wartosc > najlepsza_wartosc:
            najlepsza_wartosc = wartosc
            najlepsza_liczba = kandydat
            spadki = 0
        else:
            spadki += 1
            if spadki > 500 and kandydat > 5 * liczba:
                break

    wspolczynniki = najlepsza_liczba - indeksy
    phi = liczba / float(np.sum(wspolczynniki * delty))
    pozostale = najlepsza_liczba - liczba
    intensywnosc_kolejna = phi * max(pozostale, 1)
    return {
        "model": "Jelinski-Moranda",
        "liczba_awarii": liczba,
        "N": int(najlepsza_liczba),
        "phi": phi,
        "oczekiwane_pozostale_usterki": int(max(pozostale, 0)),
        "intensywnosc_kolejna": intensywnosc_kolejna,
        "mttf_godziny": 1.0 / intensywnosc_kolejna,
        "intensywnosci": phi * wspolczynniki,
        "logwiarygodnosc": najlepsza_wartosc,
    }


def _maksimum_zlota_proporcja(funkcja, lewa, prawa, iteracje=200):
    """Maksimum funkcji jednej zmiennej wyznaczone metoda zlotej proporcji."""
    wspolczynnik = (math.sqrt(5.0) - 1.0) / 2.0
    a, b = float(lewa), float(prawa)
    x1 = b - wspolczynnik * (b - a)
    x2 = a + wspolczynnik * (b - a)
    f1, f2 = funkcja(x1), funkcja(x2)
    for _ in range(iteracje):
        if f1 < f2:
            a, x1, f1 = x1, x2, f2
            x2 = a + wspolczynnik * (b - a)
            f2 = funkcja(x2)
        else:
            b, x2, f2 = x2, x1, f1
            x1 = b - wspolczynnik * (b - a)
            f1 = funkcja(x1)
        if abs(b - a) < 1e-12:
            break
    return (x1 + x2) / 2.0


def dopasuj_goel_okumoto(czasy, maksymalne_b=10.0):
    """
    Estymacja MLE modelu Goela-Okumoto (niejednorodny proces Poissona).

    Oczekiwana skumulowana liczba awarii oraz intensywnosc:
        mu(t)     = a * (1 - exp(-b*t))
        lambda(t) = a * b * exp(-b*t)
    Log-wiarygodnosc dla czasow awarii t_1..t_n:
        ln L = n*ln(a*b) - b*sum(t_i) - a*(1 - exp(-b*t_n))
    Dla ustalonego b estymator a ma postac domknieta:
        a = n / (1 - exp(-b*t_n))
    dlatego maksymalizujemy funkcje profilu po b: najpierw siatka logarytmiczna
    (szeroki przedzial 1e-8..10 na godzine), potem dokladne doprecyzowanie
    metoda zlotej proporcji.
    """
    tablica = np.sort(np.asarray(czasy, dtype=float))
    liczba = tablica.size
    if liczba < 2:
        raise ValueError("Model Goela-Okumoto wymaga co najmniej 2 awarii")
    if np.any(tablica <= 0):
        raise ValueError("Czasy awarii musza byc dodatnie")
    czas_koncowy = float(tablica[-1])
    suma_czasow = float(np.sum(tablica))

    def parametr_a(b):
        mianownik = 1.0 - math.exp(-b * czas_koncowy)
        if mianownik <= 0.0:
            return float("inf")
        return liczba / mianownik

    def profil_logwiarygodnosci(b):
        if b <= 0.0:
            return -np.inf
        wspolczynnik_a = parametr_a(b)
        mianownik = 1.0 - math.exp(-b * czas_koncowy)
        return liczba * math.log(wspolczynnik_a * b) - b * suma_czasow \
            - wspolczynnik_a * mianownik

    siatka = np.logspace(-8.0, math.log10(maksymalne_b), 600)
    wartosci = np.array([profil_logwiarygodnosci(b) for b in siatka])
    indeks = int(np.argmax(wartosci))
    lewa = float(siatka[max(indeks - 1, 0)])
    prawa = float(siatka[min(indeks + 1, siatka.size - 1)])
    b = _maksimum_zlota_proporcja(profil_logwiarygodnosci, lewa, prawa)
    a = parametr_a(b)
    oczekiwane_pozostale = a * math.exp(-b * czas_koncowy)
    intensywnosc_koncowa = oczekiwane_pozostale * b
    return {
        "model": "Goel-Okumoto",
        "liczba_awarii": liczba,
        "a": a,
        "b": b,
        "oczekiwane_pozostale_usterki": oczekiwane_pozostale,
        "intensywnosc_koncowa": intensywnosc_koncowa,
        "mttf_godziny": 1.0 / intensywnosc_koncowa if intensywnosc_koncowa > 0 else float("inf"),
        "logwiarygodnosc": profil_logwiarygodnosci(b),
    }


def generuj_wykres(czasy, model_jm, model_go, katalog=KATALOG_WYKRESOW):
    """
    Rysuje dopasowanie obu modeli i zapisuje wykres do katalogu wykresy/.

    Lewy panel: skumulowana liczba awarii w funkcji czasu pracy (dane, JM, GO).
    Prawy panel: intensywnosc awarii lambda(t) - JM jako funkcja schodkowa,
    GO jako krzywa ciagla. Zwraca sciezke do zapisanego pliku.
    """
    import matplotlib  # pylint: disable=import-outside-toplevel
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # pylint: disable=import-outside-toplevel

    os.makedirs(katalog, exist_ok=True)
    sciezka = os.path.join(katalog, PLIK_WYKRESU)
    numery = np.arange(1, czasy.size + 1)

    wspolczynniki = model_jm["N"] - (numery - 1)
    czasy_jm = np.cumsum(1.0 / (model_jm["phi"] * wspolczynniki))
    czasy_go = -np.log(1.0 - numery / (model_go["a"] + 1.0)) / model_go["b"]

    figura, osie = plt.subplots(1, 2, figsize=(12.0, 4.5))
    osie[0].plot(czasy, numery, "o", markersize=4, label="dane historyczne",
                 color="#1f77b4")
    osie[0].plot(czasy_jm, numery, "--", label="model Jelinskiego-Morandy",
                 color="#d62728")
    osie[0].plot(czasy_go, numery, "-.", label="model Goela-Okumoto",
                 color="#2ca02c")
    osie[0].set_xlabel("czas pracy [h]")
    osie[0].set_ylabel("skumulowana liczba awarii")
    osie[0].set_title("Dopasowanie modeli wzrostu niezawodnosci")
    osie[0].legend()
    osie[0].grid(alpha=0.3)

    osi_czasu = np.linspace(0.0, max(float(czasy[-1]) * 1.2, 1.0), 400)
    osie[1].plot(osi_czasu,
                 model_go["a"] * model_go["b"] * np.exp(-model_go["b"] * osi_czasu),
                 label="Goel-Okumoto: lambda(t)", color="#2ca02c")
    osie[1].step(czasy, model_jm["intensywnosci"], where="post",
                 label="Jelinski-Moranda: lambda_i", color="#d62728")
    osie[1].set_xlabel("czas pracy [h]")
    osie[1].set_ylabel("intensywnosc awarii [1/h]")
    osie[1].set_title("Intensywnosc awarii w czasie")
    osie[1].legend()
    osie[1].grid(alpha=0.3)

    figura.tight_layout()
    figura.savefig(sciezka, dpi=120)
    plt.close(figura)
    return sciezka


# =====================================================================
# RAPORT ZBIORCZY I URUCHOMIENIE CALOSCI
# =====================================================================

NAGLOWEK_TABELI = (
    f"{'Strategia':<16}{'Sukcesy':>9}{'Porazki':>9}{'Odrzucone':>11}"
    f"{'Wywolania':>11}{'Skutecznosc':>13}{'Czas [s]':>10}"
)


def sformatuj_wynik_strategii(wynik):
    """Formatuje jeden wiersz tabeli porownania strategii odpornosci."""
    return (
        f"{wynik.nazwa:<16}{wynik.sukcesy:>9}{wynik.porazki:>9}"
        f"{wynik.odrzucone:>11}{wynik.wywolania_procesora:>11}"
        f"{wynik.skutecznosc_proc:>12.1f}%{wynik.czas_s:>10.4f}"
    )


def _porownaj_strategie(prawdopodobienstwo_awarii, liczba_transakcji, ziarno):
    """Uruchamia trzy strategie i zwraca (wyniki, linie tabeli raportu)."""
    tryby = ("naiwny", "retry", "retry+breaker")
    wyniki = [uruchom_strategie(tryb, liczba_transakcji, ziarno,
                                prawdopodobienstwo_awarii) for tryb in tryby]
    linie = [
        f"Awaryjnosc procesora: {prawdopodobienstwo_awarii:.0%}, "
        f"liczba transakcji: {liczba_transakcji}, ziarno: {ziarno}",
        "",
        NAGLOWEK_TABELI,
    ]
    linie.extend(sformatuj_wynik_strategii(wynik) for wynik in wyniki)
    return wyniki, linie


def zbuduj_sekcje_odpornosci(liczba_transakcji=60, ziarno=2026):
    """Uruchamia strategie w dwoch scenariuszach i zwraca linie raportu."""
    linie = [
        "",
        "-" * 78,
        "1. WZORCE ODPORNOSCI - PRZELEW ZEWNETRZNY",
        "-" * 78,
        "Scenariusz A: procesor zawodny w 30% (domyslna konfiguracja SUT).",
    ]
    wyniki_a, tabela_a = _porownaj_strategie(0.3, liczba_transakcji, ziarno)
    linie.extend(tabela_a)
    naiwny_a, retry_a, _ = wyniki_a
    linie.append("")
    linie.append(
        f"Retry podniosl skutecznosc z {naiwny_a.skutecznosc_proc:.1f}% do "
        f"{retry_a.skutecznosc_proc:.1f}% kosztem "
        f"{retry_a.wywolania_procesora - naiwny_a.wywolania_procesora} "
        "dodatkowych wywolan procesora."
    )
    linie.append("")
    linie.append("Scenariusz B: procesor trwale niedostepny (awaryjnosc 100%).")
    wyniki_b, tabela_b = _porownaj_strategie(1.0, liczba_transakcji, ziarno)
    linie.extend(tabela_b)
    naiwny_b, retry_b, breaker_b = wyniki_b
    linie.append("")
    linie.append(
        "Bez bezpiecznika kazda transakcja generuje pelny zestaw ponowien: "
        f"{retry_b.wywolania_procesora} wywolan procesora zamiast "
        f"{naiwny_b.wywolania_procesora}, czyli retry bez bezpiecznika "
        "zwielokrotnia obciazenie niedostepnej zaleznosci."
    )
    linie.append(
        f"Bezpiecznik odrzucil {breaker_b.odrzucone} transakcji bez wywolywania "
        f"procesora (lacznie {breaker_b.wywolania_procesora} wywolan zamiast "
        f"{retry_b.wywolania_procesora}), skracajac czas reakcji na awarie."
    )
    return linie


def zbuduj_sekcje_modeli():
    """Dopasowuje modele wzrostu niezawodnosci i zwraca linie raportu."""
    linie = ["", "-" * 78, "2. MODELE WZROSTU NIEZAWODNOSCI", "-" * 78]
    if not os.path.exists(PLIK_USTEREK):
        linie.append(
            f"Brak pliku {PLIK_USTEREK} - dopasowanie modeli pominieto. "
            "Uruchom: python generuj_usterki_historyczne.py"
        )
        return linie

    ramka = wczytaj_usterki()
    czasy = czasy_awarii(ramka)
    model_jm = dopasuj_jelinski_moranda(czasy)
    model_go = dopasuj_goel_okumoto(czasy)

    linie.append(
        f"Liczba usterek w historii: {czasy.size}, "
        f"ostatnia awaria po {czasy[-1]:.2f} h pracy"
    )
    linie.append("")
    linie.append("Jelinski-Moranda (model skonczonej liczby usterek):")
    linie.append(f"  N (estymowana liczba usterek) = {model_jm['N']}")
    linie.append(f"  phi (intensywnosc na usterke) = {model_jm['phi']:.6f} 1/h")
    linie.append(
        f"  oczekiwane pozostale usterki   = "
        f"{model_jm['oczekiwane_pozostale_usterki']}"
    )
    linie.append(
        f"  lambda po ostatniej awarii    = {model_jm['intensywnosc_kolejna']:.6f} 1/h"
    )
    linie.append(f"  MTBF                          = {model_jm['mttf_godziny']:.2f} h")
    linie.append(f"  log-wiarygodnosc              = {model_jm['logwiarygodnosc']:.2f}")
    linie.append("")
    linie.append("Goel-Okumoto (niejednorodny proces Poissona):")
    linie.append(f"  a (oczekiwana liczba usterek) = {model_go['a']:.2f}")
    linie.append(f"  b (tempo wzrostu)             = {model_go['b']:.6f} 1/h")
    linie.append(
        f"  oczekiwane pozostale usterki  = "
        f"{model_go['oczekiwane_pozostale_usterki']:.2f}"
    )
    linie.append(
        f"  lambda po ostatniej awarii    = {model_go['intensywnosc_koncowa']:.6f} 1/h"
    )
    linie.append(f"  MTBF                          = {model_go['mttf_godziny']:.2f} h")
    linie.append(f"  log-wiarygodnosc              = {model_go['logwiarygodnosc']:.2f}")
    linie.append("")
    lepszy = "Jelinski-Moranda" if model_jm["logwiarygodnosc"] >= model_go["logwiarygodnosc"] \
        else "Goel-Okumoto"
    linie.append(
        f"Lepsze dopasowanie (wieksza log-wiarygodnosc, oba modele maja po 2 "
        f"parametry): {lepszy}."
    )

    try:
        sciezka = generuj_wykres(czasy, model_jm, model_go)
        linie.append(f"Wykres zapisano w pliku: {sciezka}")
    except (ImportError, OSError) as blad:
        linie.append(f"Nie udalo sie zapisac wykresu: {blad}")
    return linie


def main():
    """Uruchamia pomiary P5 i zapisuje raport do wyniki_p5.txt."""
    print("=" * 78)
    print("BLOK P5: AUTOMATYZACJA, MODELE WZROSTU NIEZAWODNOSCI, WZORCE ODPORNOSCI")
    print("Zespol D - SUT: BankSystem z NSI1.py")
    print("=" * 78)

    linie = ["BLOK P5 - RAPORT POMIAROW", "=" * 78]
    linie += zbuduj_sekcje_odpornosci()
    linie += zbuduj_sekcje_modeli()

    for linia in linie[2:]:
        print(linia)

    with open(PLIK_WYNIKOW, "w", encoding="utf-8") as plik:
        plik.write("\n".join(linie) + "\n")
    print(f"\nRaport zapisano w pliku: {os.path.abspath(PLIK_WYNIKOW)}")


if __name__ == "__main__":
    main()
