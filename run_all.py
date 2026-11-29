"""
Automatyzacja projektu NSI - Zespol D (blok P5).

Uruchamia jednym poleceniem wszystkie etapy projektu:
  1. testy jednostkowe z blokow P2, P3 i P5 (pytest, konfiguracja w pytest.ini),
  2. pomiary wspolbieznosci (NSI5.py, blok P4),
  3. analize statyczna i metryki (NSI6.py, blok P4),
  4. wzorce odpornosci i modele wzrostu niezawodnosci (NSI7.py, blok P5).

Kod wyjscia jest rozny od zera, jesli dowolny etap zakonczy sie bledem,
dzieki czemu ten sam skrypt moze byc uzyty jako bramka w CI.

Uruchomienie:  python run_all.py
"""

import subprocess
import sys
import time

ETAPY = [
    ("Testy jednostkowe (bloki P2, P3, P5)", ["-m", "pytest"]),
    ("Pomiary wspolbieznosci (blok P4)", ["NSI5.py"]),
    ("Analiza statyczna kodu (blok P4)", ["NSI6.py"]),
    ("Wzorce odpornosci i modele wzrostu (blok P5)", ["NSI7.py"]),
]


def uruchom_etap(nazwa, argumenty):
    """Uruchamia pojedynczy etap i zwraca (nazwa, kod_wyjscia, czas_s)."""
    print("=" * 78)
    print(f"ETAP: {nazwa}")
    print("=" * 78)
    start = time.perf_counter()
    wynik = subprocess.run([sys.executable, *argumenty], check=False)
    czas = time.perf_counter() - start
    print(f"-> kod wyjscia: {wynik.returncode}, czas: {czas:.2f} s\n")
    return nazwa, wynik.returncode, czas


def main():
    """Uruchamia wszystkie etapy i wypisuje podsumowanie."""
    print("AUTOMATYZACJA PROJEKTU NSI - ZESPOL D (blok P5)\n")
    wyniki = [uruchom_etap(nazwa, argumenty) for nazwa, argumenty in ETAPY]

    print("=" * 78)
    print("PODSUMOWANIE")
    print("=" * 78)
    for nazwa, kod_wyjscia, czas in wyniki:
        status = "OK" if kod_wyjscia == 0 else "BLAD"
        print(f"{status:>5} | {czas:7.2f} s | {nazwa}")

    niepowodzenia = [nazwa for nazwa, kod_wyjscia, _ in wyniki if kod_wyjscia != 0]
    if niepowodzenia:
        print(f"\nNiepowodzenia: {', '.join(niepowodzenia)}")
        return 1
    print("\nWszystkie etapy zakonczone powodzeniem.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
