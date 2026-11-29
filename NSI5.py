import threading
import time
from decimal import Decimal
from NSI1 import BankSystem

# ========================================================
# TEST WSPÓŁBIEŻNOŚCI (Zadanie 3.1 i 3.2)
# ========================================================
def uruchom_test_wspolbieznosci():
    """
    Test weryfikujący bezpieczeństwo wątkowe dla metody przelew, która w 
    wersji zespołu D powinna być zablokowana lockiem, oraz metody wplac, 
    która tego locka nie ma.
    """
    bank = BankSystem()
    # Zakładam konta z cyframi kontrolnymi modulo 10
    bank.utworz_konto("1234567895", "Zrodlo", 10000)
    bank.utworz_konto("9876543215", "Cel", 0)

    # 1. Metoda przelew (chroniona threading.Lock() wg kodu SUT Zespołu D)
    def wykonaj_przelew():
        try:
            # Ze wzgledu na usterke * 100 w przelewach z P2, musimy przelac małą kwotę np 1
            bank.przelew("1234567895", "9876543215", Decimal("1"))
        except ValueError:
            pass # Ignorujemy ewentualne braki srodkow

    watki = [threading.Thread(target=wykonaj_przelew) for _ in range(100)]
    
    start_time = time.time()
    for w in watki:
        w.start()
    for w in watki:
        w.join()
    
    print("=== Wynik testu współbieżności dla przelewu (100 wątków) ===")
    print(f"Oczekiwane saldo konta Cel: 10000 (100 * 1 * 100 [usterka])")
    print(f"Rzeczywiste saldo konta Cel: {bank.konta['9876543215'].saldo}")
    
    # 2. Metoda wplac (BRAK LOCKA W SUT)
    bank.utworz_konto("1111111119", "Wplaty", 0)
    
    def wykonaj_wplate():
        bank.wplac("1111111119", Decimal("10"))
        
    watki_wplat = [threading.Thread(target=wykonaj_wplate) for _ in range(1000)]
    for w in watki_wplat:
        w.start()
    for w in watki_wplat:
        w.join()
        
    print("\n=== Wynik testu współbieżności dla wplat (1000 wątków) ===")
    print(f"Oczekiwane saldo konta Wplaty: 10000 (1000 * 10)")
    print(f"Rzeczywiste saldo konta Wplaty: {bank.konta['1111111119'].saldo}")
    if bank.konta['1111111119'].saldo != Decimal("10000"):
        print("WYKRYTO NIESPÓJNOŚĆ (RACE CONDITION) W METODZIE WPLAC!")

# ========================================================
# TESTY OBCIĄŻENIOWE I PRZEPUSTOWOŚĆ (Zadanie 3.3, 3.4, 3.5)
# ========================================================
def uruchom_test_obciazeniowy():
    """
    Test porównujący czas wykonania 10 000 wpłat sekwencyjnie i równolegle 
    oraz obliczający przepustowość w obu przypadkach.
    """
    liczba_operacji = 10000
    
    print("\n=== Test obciążeniowy (sekwencyjny) ===")
    bank_seq = BankSystem()
    bank_seq.utworz_konto("2222222228", "Seq", 0)
    
    start_seq = time.time()
    for _ in range(liczba_operacji):
        bank_seq.wplac("2222222228", Decimal("1"))
    czas_seq = time.time() - start_seq
    przepustowosc_seq = liczba_operacji / czas_seq
    print(f"Czas wykonania 10 000 operacji sekwencyjnie: {czas_seq:.4f} s")
    print(f"Przepustowość sekwencyjna: {przepustowosc_seq:.0f} op/s")

    print("\n=== Test obciążeniowy (równoległy - 100 wątków po 100 wpłat) ===")
    bank_par = BankSystem()
    bank_par.utworz_konto("3333333337", "Par", 0)
    
    def rob_paczke_wplat():
        for _ in range(100):
            bank_par.wplac("3333333337", Decimal("1"))
            
    watki = [threading.Thread(target=rob_paczke_wplat) for _ in range(100)]
    
    start_par = time.time()
    for w in watki:
        w.start()
    for w in watki:
        w.join()
    czas_par = time.time() - start_par
    przepustowosc_par = liczba_operacji / czas_par
    print(f"Czas wykonania 10 000 operacji równolegle: {czas_par:.4f} s")
    print(f"Przepustowość równoległa: {przepustowosc_par:.0f} op/s")

if __name__ == "__main__":
    for i in range(1, 4):
        print(f"\n--- URUCHOMIENIE NR {i} ---")
        uruchom_test_wspolbieznosci()
    uruchom_test_obciazeniowy()