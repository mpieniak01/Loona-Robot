# Pakiet prób nowych funkcji Loony

Używaj jednej sesji robota na raz. Wykonaj pojedynczą zmianę i zapisz osobno fizyczną reakcję oraz odebraną odpowiedź. Przykład wpisu `A01 | suwak 23 → 24 → 23 | odpowiedź zapisu ... | odczyt ...`. Do odczytu stanu wykorzystaj obecny pilot po zamknięciu sesji aplikacji.

## Pomiar głowy i uszu w Web Pilocie

W aktywnej sesji potwierdź gotowość operatora. W **Głowa i uszy** ustawiaj jedną pozycję na raz. Głowa używa nastaw `100–1300` z pozycją wyjściową `400`. Każde ucho używa `600–2400` z pozycją wyjściową `1200` (uszy położone do tyłu). Zapisz zmianę fizyczną i wartości z dziennika. Przy uszach sprawdź z zewnątrz, które ucho się porusza. Jazda i STOP zachowują ostatnie wysłane pozycje głowy i uszu. Aby wrócić do ustawień początkowych, ustaw głowę na `400` i oba uszy na `1200`.

## Próby odkrywcze w Hello Loona

Użyj funkcji aplikacji i zapisuj efekt oraz ramkę, jeśli jest dostępna w logu. Gdy ponowny odczyt wymaga Web Pilota, zakończ sesję aplikacji, zrób **Odczytaj stan** i przełączaj klientów po kolei. Status `OK` dla fizycznego efektu nie potwierdza formatu odpowiedzi, jeżeli zabrakło zapisu ramki.

| ID | Akcja operatora | Jak zamknąć próbę |
| --- | --- | --- |
| A01 | Zapisz poziom głośności. W ustawieniach aplikacji zmień go o jeden krok i sprawdź odsłuch z głośnika. | Odczytaj nowe `volume`, zapisz odpowiedź zapisu, przywróć poziom wyjściowy i potwierdź przywrócenie kolejnym odczytem. |
| A02 | Zapisz położenie suwaka jasności. Zmień o jeden krok, przyjrzyj się LCD i każdemu uchu osobno. Jeśli można łatwo przywrócić ustawienie, sprawdź też minimum. | Zapisz efekt osobno dla LCD, mimiki i obu diod. Zarejestruj odpowiedź i przywróć jasność. |
| A03 | Przy nieruchomym podwoziu wykonaj małe wychylenia głowy poziomo i pionowo w „Wesołym wyścigu”. Każdy gest wykonaj z osobna i puść kontroler. | Zapisz osobno ramki gestu i puszczenia, fizyczny kierunek, pozycję po puszczeniu i ewentualny ruch podwozia. Przy nieoczekiwanym ruchu zakończ próbę. |
| A04 | Zmień pozycję tylko lewego ucha, wróć do początku i powtórz dla prawego. | Zapisz, które pola ramki się zmieniły, które ucho się poruszyło i jaki był kierunek. Przywróć oba suwaki. |
| A05 | Przy nieruchomej Loonie przełącz wykrywanie przeszkód w aplikacji. Pokaż i usuń przeszkodę przed robotem w tym samym położeniu robota. | Rozróżnij odpowiedź na zmianę ustawienia od zdarzenia pojawienia się przeszkody. Jeśli zdarzenia nie udało się odczytać, zapisz to. Przywróć ustawienie. |
| A06 | Osobno obserwuj złożenie robota i rozpoczęcie ładowania. Na końcu użyj opcji snu w aplikacji, jeśli jest dostępna. | Zapisz tryb i postawę przed zmianą, podczas ładowania i po przebudzeniu. Sprawdź, co przestaje odpowiadać przez LAN i kiedy można ponownie otworzyć pilota. |

## Testy automatyczne bez robota

Samodzielny pakiet ma już testy ramek, odbioru, mapowania kierunków, STOP, akcji, WebRTC i kontraktu HTTP na symulowanych połączeniach. Uruchom z katalogu repozytorium:

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -q
```

[Mapa ramek i poziomy potwierdzenia](mapa-funkcji-loony.md#ramki-lan-i-interpretacja-odpowiedzi) · [API i dziennik](../loona_robot/http/router.py) · [testy LAN](../tests/test_loona_lan.py)
