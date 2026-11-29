import subprocess
import sys

PLIK_SUT = "NSI1.py"
PLIK_WYNIKOWY = "wyniki_statyczne.txt"

def uruchom_narzedzie(nazwa, argumenty):
    naglowek = f"\n{'='*60}\n{nazwa}\n{'='*60}\n"
    print(naglowek, end="")
    
    # Używamy sys.executable -m, żeby uniknąć błędów PATH na Windows
    komenda = [sys.executable, "-m"] + argumenty
    wynik = subprocess.run(komenda, capture_output=True, text=True)
    
    wyjscie = wynik.stdout
    if wynik.stderr:
        wyjscie += "\n[STDERR]:\n" + wynik.stderr
        
    print(wyjscie)
    return naglowek + wyjscie

if __name__ == "__main__":
    raport = f"ANALIZA STATYCZNA PLIKU: {PLIK_SUT}\n"
    
    # 1. Złożoność cyklomatyczna (McCabe) ze średnią (-s -a)
    raport += uruchom_narzedzie(
        "1. RADON - Złożoność cyklomatyczna (CC)", 
        ["radon", "cc", PLIK_SUT, "-s", "-a"]
    )
    
    # 2. Indeks utrzymywalności (Maintainability Index) (-s)
    raport += uruchom_narzedzie(
        "2. RADON - Indeks utrzymywalności (MI)", 
        ["radon", "mi", PLIK_SUT, "-s"]
    )
    
    # 3. Analiza stylu i błędów - Flake8
    raport += uruchom_narzedzie(
        "3. FLAKE8 - Analiza stylu i podejrzanych wzorców", 
        ["flake8", PLIK_SUT]
    )
    
    # 4. Analiza kodu - Pylint
    raport += uruchom_narzedzie(
        "4. PYLINT - Szczegółowa analiza statyczna", 
        ["pylint", PLIK_SUT]
    )

    with open(PLIK_WYNIKOWY, "w", encoding="utf-8") as f:
        f.write(raport)
        
    print(f"\nGotowe! Pełny wynik został zapisany do pliku: {PLIK_WYNIKOWY}")