"""
Generator syntetycznej historii usterek (usterki_historyczne.csv).

Sekcja 9 dokumentacji SUT opisuje plik usterki_historyczne.csv o kolumnach:
nr_usterki, czas_wykrycia_h, modul, dotkliwosc. Prawdziwy dziennik eksploatacji
nie jest czescia repozytorium, dlatego ten skrypt tworzy zbior zastepczy
wygenerowany z modelu Goela-Okumoto (niejednorodny proces Poissona):
    mu(t) = a * (1 - exp(-b * t)),  a = 120,  b = 0.02 1/h,  horyzont 260 h
Dane sluza do sprawdzenia estymatorow z NSI7.py. W raporcie P5 musza byc
wyraznie oznaczone jako SYNTETYCZNE (do podmiany na plik od prowadzacego).

Uruchomienie:  python generuj_usterki_historyczne.py
"""

import csv
import math
import random

ZIARNO = 2026
PARAMETR_A = 120.0
PARAMETR_B = 0.02
HORYZONT_H = 260.0
PLIK_WYJSCIOWY = "usterki_historyczne.csv"

MODULY = ("BankSystem", "Konto", "ZewnetrznyProcesor")
WAGI_MODULOW = (0.5, 0.3, 0.2)
DOTKLIWOSCI = ("drobna", "powazna", "krytyczna")
WAGI_DOTKLIWOSCI = (0.75, 0.2, 0.05)


def probka_poissona(generator, wartosc_oczekiwana):
    """Liczba zdarzen z rozkladu Poissona (algorytm Knutha)."""
    if wartosc_oczekiwana <= 0:
        return 0
    granica = math.exp(-wartosc_oczekiwana)
    iloczyn = 1.0
    licznik = 0
    while True:
        iloczyn *= generator.random()
        if iloczyn <= granica:
            return licznik
        licznik += 1


def generuj_usterki(ziarno=ZIARNO):
    """
    Zwraca liste krotek (nr_usterki, czas_wykrycia_h, modul, dotkliwosc).

    Kandydaci na usterki pochodza z procesu Poissona o stalej intensywnosci
    a*b, a kazdy z nich jest przyjmowany z prawdopodobienstwem
    lambda(t)/(a*b) = exp(-b*t) (metoda thinningu). Dzieki temu otrzymujemy
    realizacje procesu Goela-Okumoto z zadanymi parametrami.
    """
    generator = random.Random(ziarno)
    maksymalna_intensywnosc = PARAMETR_A * PARAMETR_B
    liczba_kandydatow = probka_poissona(generator,
                                        maksymalna_intensywnosc * HORYZONT_H)
    kandydaci = sorted(generator.uniform(0.0, HORYZONT_H)
                       for _ in range(liczba_kandydatow))
    czasy = [czas for czas in kandydaci
             if generator.random() < math.exp(-PARAMETR_B * czas)]

    wiersze = []
    poprzedni_czas = -1.0
    for numer, czas in enumerate(czasy, start=1):
        czas = round(czas, 2)
        if czas <= poprzedni_czas:
            czas = round(poprzedni_czas + 0.01, 2)
        poprzedni_czas = czas
        modul = generator.choices(MODULY, weights=WAGI_MODULOW)[0]
        dotkliwosc = generator.choices(DOTKLIWOSCI, weights=WAGI_DOTKLIWOSCI)[0]
        wiersze.append((numer, czas, modul, dotkliwosc))
    return wiersze


def zapisz(wiersze, sciezka=PLIK_WYJSCIOWY):
    """Zapisuje historie usterek w formacie CSV opisanym w sekcji 9."""
    with open(sciezka, "w", newline="", encoding="utf-8") as plik:
        pisarz = csv.writer(plik)
        pisarz.writerow(["nr_usterki", "czas_wykrycia_h", "modul", "dotkliwosc"])
        pisarz.writerows(wiersze)
    return sciezka


def main():
    wiersze = generuj_usterki()
    sciezka = zapisz(wiersze)
    print(f"Zapisano {len(wiersze)} syntetycznych usterek do pliku: {sciezka}")
    print(f"Model generujacy: Goel-Okumoto, a={PARAMETR_A}, b={PARAMETR_B} 1/h, "
          f"horyzont {HORYZONT_H} h, ziarno {ZIARNO}")


if __name__ == "__main__":
    main()
