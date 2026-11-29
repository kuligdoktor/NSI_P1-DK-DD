"""
Testy bloku P5 (NSI7.py): wzorce odpornosci i modele wzrostu niezawodnosci.

Wszystkie testy sa deterministyczne:
 - ponawianie korzysta z wstrzyknietego "zegara" zamiast time.sleep,
 - bezpiecznik korzysta z wstrzyknietego licznika czasu,
 - ZewnetrznyProcesor jest zastepowany klasa ProcesorStub o zadanym wzorcu awarii.

Uruchomienie:  python -m pytest test_NSI7.py -v
"""

import math
import random
from decimal import Decimal

import pytest

from NSI1 import BankSystem, ProcesorNiedostepny
from NSI7 import (CircuitBreaker, ObwodOtwarty, PolitykaPonawiania,
                  dopasuj_goel_okumoto, dopasuj_jelinski_moranda, numer_konta,
                  ponawiaj, przelew_zewnetrzny_odporny, uruchom_strategie)

KWOTA = Decimal("100")


class ProcesorStub:
    """Zamiennik ZewnetrznegoProcesora sterowany lista awarii (True = awaria)."""

    def __init__(self, wzorzec_awarii=()):
        self.wzorzec_awarii = list(wzorzec_awarii)
        self.licznik_wywolan = 0

    def wyslij_przelew(self, numer_konta_docelowego, kwota):
        self.licznik_wywolan += 1
        pozycja = self.licznik_wywolan - 1
        if pozycja < len(self.wzorzec_awarii) and self.wzorzec_awarii[pozycja]:
            raise ProcesorNiedostepny("stub: procesor niedostepny")
        return {
            "status": "zaksiegowano",
            "numer_referencyjny": f"REF{self.licznik_wywolan:06d}",
        }


class ZegarSterowany:
    """Reczny zegar monotoniczny do testow bezpiecznika."""

    def __init__(self, czas_poczatkowy=0.0):
        self.czas = float(czas_poczatkowy)

    def __call__(self):
        return self.czas


def _polityka(proby=3, bazowe=0.01, mnoznik=2.0, maksymalne=1.0):
    return PolitykaPonawiania(proby=proby, bazowe_opoznienie_s=bazowe,
                              mnoznik_backoffu=mnoznik,
                              maksymalne_opoznienie_s=maksymalne)


# =====================================================================
# WZORZEC PONAWIANIA
# =====================================================================

def test_ponawianie_sukces_po_trzeciej_probie(bank):
    """Dwie awarie procesora, trzecia proba konczy sie sukcesem."""
    procesor = ProcesorStub([True, True, False])
    saldo_przed = bank.konta[numer_konta("123456789")].saldo

    wynik = przelew_zewnetrzny_odporny(
        bank, numer_konta("123456789"), "PL12345678", KWOTA,
        polityka=_polityka(), procesor=procesor, zegar=lambda _: None)

    assert wynik["status"] == "zaksiegowano"
    assert procesor.licznik_wywolan == 3
    # Idempotencja: saldo obciazone dokladnie raz, mimo trzech wywolan procesora
    assert bank.konta[numer_konta("123456789")].saldo == saldo_przed - KWOTA


def test_ponawianie_wyczerpanie_prob(bank):
    """Po wyczerpaniu prob propagowany jest ProcesorNiedostepny."""
    procesor = ProcesorStub([True] * 5)
    saldo_przed = bank.konta[numer_konta("123456789")].saldo

    with pytest.raises(ProcesorNiedostepny):
        przelew_zewnetrzny_odporny(
            bank, numer_konta("123456789"), "PL12345678", KWOTA,
            polityka=_polityka(proby=3), procesor=procesor,
            zegar=lambda _: None)

    assert procesor.licznik_wywolan == 3
    assert bank.konta[numer_konta("123456789")].saldo == saldo_przed


def test_ponawianie_backoff_wykladniczy():
    """Kolejne opoznienia rosna zgodnie z mnoznikiem backoffu."""
    opoznienia = []

    @ponawiaj(polityka=_polityka(proby=3, bazowe=0.01, mnoznik=2.0),
              zegar=opoznienia.append)
    def zawsze_pada():
        raise ProcesorNiedostepny("awaria")

    with pytest.raises(ProcesorNiedostepny):
        zawsze_pada()

    assert opoznienia == pytest.approx([0.01, 0.02])


def test_ponawianie_nie_ponawia_bledow_biznesowych(bank):
    """ValueError (np. brak srodkow) nie jest ponawiany."""
    procesor = ProcesorStub()
    with pytest.raises(ValueError):
        przelew_zewnetrzny_odporny(
            bank, numer_konta("123456789"), "PL12345678", Decimal("999999"),
            polityka=_polityka(), procesor=procesor, zegar=lambda _: None)
    assert procesor.licznik_wywolan == 0


def test_ponawianie_waliduje_typ_kwoty(bank):
    """Kwota innego typu niz liczba jest odrzucana komunikatem TypeError."""
    with pytest.raises(TypeError):
        przelew_zewnetrzny_odporny(
            bank, numer_konta("123456789"), "PL12345678", "100",
            polityka=_polityka(), procesor=ProcesorStub(),
            zegar=lambda _: None)


def test_polityka_ponawiania_waliduje_parametry():
    """Niepoprawne parametry polityki sa odrzucane."""
    with pytest.raises(ValueError):
        _polityka(proby=0)
    with pytest.raises(ValueError):
        _polityka(mnoznik=0.5)
    with pytest.raises(ValueError):
        PolitykaPonawiania(jitter=1.0)


# =====================================================================
# WZORZEC BEZPIECZNIKA (CIRCUIT BREAKER)
# =====================================================================

def _przelew_przez_bezpiecznik(bank, breaker, procesor):
    """Pomocnik: pojedyncza transakcja przez bezpiecznik bez ponawiania."""
    return przelew_zewnetrzny_odporny(
        bank, numer_konta("123456789"), "PL12345678", KWOTA,
        polityka=_polityka(proby=1), breaker=breaker, procesor=procesor,
        zegar=lambda _: None)


def test_bezpiecznik_otwiera_sie_po_progu(bank):
    """Po przekroczeniu progu awarii bezpiecznik odrzuca zadania bez wywolania procesora."""
    zegar = ZegarSterowany()
    procesor = ProcesorStub([True] * 10)
    breaker = CircuitBreaker(prog_bledow=2, czas_otwarcia_s=1000.0, zegar=zegar)

    for _ in range(2):
        with pytest.raises(ProcesorNiedostepny):
            _przelew_przez_bezpiecznik(bank, breaker, procesor)

    assert breaker.stan == CircuitBreaker.STAN_OTWARTY
    liczba_wywolan = procesor.licznik_wywolan

    with pytest.raises(ObwodOtwarty):
        _przelew_przez_bezpiecznik(bank, breaker, procesor)

    assert procesor.licznik_wywolan == liczba_wywolan
    assert breaker.liczba_odrzucen == 1


def test_bezpiecznik_stan_polotwarty_zamyka_obwod(bank):
    """Po czasie otwarcia bezpiecznik przepuszcza probe i zamyka sie po sukcesie."""
    zegar = ZegarSterowany()
    procesor = ProcesorStub([True, False])
    breaker = CircuitBreaker(prog_bledow=1, czas_otwarcia_s=10.0, zegar=zegar)

    with pytest.raises(ProcesorNiedostepny):
        _przelew_przez_bezpiecznik(bank, breaker, procesor)
    assert breaker.stan == CircuitBreaker.STAN_OTWARTY

    zegar.czas = 5.0
    assert breaker.stan == CircuitBreaker.STAN_OTWARTY

    zegar.czas = 10.0
    assert breaker.stan == CircuitBreaker.STAN_POLOTWARTY

    wynik = _przelew_przez_bezpiecznik(bank, breaker, procesor)
    assert wynik["status"] == "zaksiegowano"
    assert breaker.stan == CircuitBreaker.STAN_ZAMKNIETY


def test_bezpiecznik_ignoruje_bledy_biznesowe(bank):
    """ValueError z SUT nie jest awaria zaleznosci i nie otwiera bezpiecznika."""
    breaker = CircuitBreaker(prog_bledow=1, czas_otwarcia_s=10.0,
                             zegar=ZegarSterowany())

    with pytest.raises(ValueError):
        przelew_zewnetrzny_odporny(
            bank, numer_konta("123456789"), "PL12345678", Decimal("999999"),
            polityka=_polityka(proby=1), breaker=breaker,
            procesor=ProcesorStub(), zegar=lambda _: None)

    assert breaker.stan == CircuitBreaker.STAN_ZAMKNIETY
    assert breaker.liczba_awarii == 0


def test_bezpiecznik_waliduje_parametry():
    """Niepoprawne parametry bezpiecznika sa odrzucane."""
    with pytest.raises(ValueError):
        CircuitBreaker(prog_bledow=0)
    with pytest.raises(ValueError):
        CircuitBreaker(czas_otwarcia_s=-1.0)


# =====================================================================
# MODELE WZROSTU NIEZAWODNOSCI
# =====================================================================

def _symuluj_jelinski_moranda(liczba_usterek, phi, ziarno=7):
    """Symuluje czasy awarii z modelu JM o znanych parametrach."""
    generator = random.Random(ziarno)
    czasy = []
    czas = 0.0
    for numer in range(1, liczba_usterek + 1):
        czas += generator.expovariate(phi * (liczba_usterek - numer + 1))
        czasy.append(czas)
    return czasy


def test_model_jelinskiego_morandy_odtwarza_parametry():
    """Dla przycietej historii (obserwujemy 40 z 50 usterek) MLE wskazuje rezerwe."""
    phi = 0.02
    wszystkie = _symuluj_jelinski_moranda(50, phi)
    model = dopasuj_jelinski_moranda(wszystkie[:40])

    assert model["liczba_awarii"] == 40
    assert 40 < model["N"] <= 65
    assert 0.5 * phi <= model["phi"] <= 2.0 * phi
    assert model["oczekiwane_pozostale_usterki"] > 0
    assert model["mttf_godziny"] > 0


def test_model_jm_dla_pelnej_historii_osiaga_granice():
    """Gdy obserwujemy wszystkie awarie modelu, MLE nie wskazuje juz rezerwy."""
    model = dopasuj_jelinski_moranda(_symuluj_jelinski_moranda(40, 0.02))

    assert model["N"] == 40
    assert model["oczekiwane_pozostale_usterki"] == 0
    assert model["intensywnosc_kolejna"] > 0


def test_model_goel_okumoto_odtwarza_parametry():
    """Dane wygenerowane z modelu GO pozwalaja odtworzyc a i b."""
    parametr_a, parametr_b, liczba_usterek = 100.0, 0.01, 80
    czasy = [-math.log(1.0 - numer / parametr_a) / parametr_b
             for numer in range(1, liczba_usterek + 1)]

    model = dopasuj_goel_okumoto(czasy)

    assert 0.85 * parametr_a <= model["a"] <= 1.15 * parametr_a
    assert 0.85 * parametr_b <= model["b"] <= 1.15 * parametr_b
    assert model["intensywnosc_koncowa"] > 0
    assert model["oczekiwane_pozostale_usterki"] > 0


def test_modele_waliduja_dane():
    """Zbyt krotka lub niepoprawna historia usterek jest odrzucana."""
    with pytest.raises(ValueError):
        dopasuj_jelinski_moranda([3.0])
    with pytest.raises(ValueError):
        dopasuj_goel_okumoto([3.0])
    with pytest.raises(ValueError):
        dopasuj_jelinski_moranda([1.0, 1.0])
    with pytest.raises(ValueError):
        dopasuj_goel_okumoto([0.0, 5.0])


# =====================================================================
# POMOCNIKI I POMIARY ZBIORCZE
# =====================================================================

def test_numer_konta_ma_poprawna_cyfre_kontrolna():
    """Dziesiata cyfra numeru to suma pierwszych dziewieciu modulo 10."""
    for pierwsze_dziewiec in ("123456789", "987654321", "111111111", "000000000"):
        numer = numer_konta(pierwsze_dziewiec)
        assert len(numer) == 10
        assert int(numer[-1]) == sum(int(cyfra) for cyfra in numer[:9]) % 10
        assert BankSystem._numer_poprawny(numer)


def test_numer_konta_odrzuca_niepoprawne_dane():
    """Numer inny niz 9 cyfr jest odrzucany."""
    with pytest.raises(ValueError):
        numer_konta("12345678")
    with pytest.raises(ValueError):
        numer_konta("1234567890")
    with pytest.raises(ValueError):
        numer_konta("12345678X")


def test_uruchom_strategie_bilansuje_transakcje():
    """Kazda transakcja konczy sie sukcesem, porazka albo odrzuceniem."""
    wynik = uruchom_strategie("retry+breaker", liczba_transakcji=20, ziarno=3)

    assert wynik.liczba_transakcji == 20
    assert wynik.sukcesy + wynik.porazki + wynik.odrzucone == 20
    assert wynik.wywolania_procesora >= wynik.sukcesy
    assert 0.0 <= wynik.skutecznosc_proc <= 100.0


def test_uruchom_strategie_odrzuca_nieznany_tryb():
    """Nieznana nazwa strategii jest bledem programisty."""
    with pytest.raises(ValueError):
        uruchom_strategie("magiczny-retry", liczba_transakcji=1)
