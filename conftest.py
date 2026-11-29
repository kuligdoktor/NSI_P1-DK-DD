"""
Wspolne fixture i pomocniki dla testow blokow P2-P5 (Zespol D).

Fixture `bank` jest nadpisywany lokalnie w NSI2.py i NSI4.py, wiec moduly
z blokow P2/P3 nie zmieniaja zachowania. Nowe testy (P5) korzystaja z wersji
z tego pliku: dwa konta o poprawnych numerach i znanym saldzie.
"""

from decimal import Decimal

import pytest

from NSI1 import BankSystem
from NSI7 import numer_konta


@pytest.fixture
def bank():
    """BankSystem z dwoma kontami (10 000 PLN i 1 000 PLN)."""
    system = BankSystem()
    system.utworz_konto(numer_konta("123456789"), "Klient A", Decimal("10000"))
    system.utworz_konto(numer_konta("987654321"), "Klient B", Decimal("1000"))
    return system
