# Approval-first CRM: case study

**Problem.** If an automated draft goes straight into the CRM, a misread email becomes a wrong customer record.

**Solution.** The tool proposes a change with quotes from the email. A person corrects, rejects or approves one specific version. Only that version is written, together with its audit log entry.

**Measured result.** On 40 synthetic test cases, applying every draft would have written wrong data in 28 of 34 cases. With a simulated reviewer who knows the answers: 20 correct writes, 0 wrong ones and 0 changes without approval (`make eval`). On a hidden set of 40 cases: 28 of 32, then 0 and 0 (`make eval-holdout`).

**What a measurement changed.** The simple rules filled all five fields correctly in only 3 of 30 test proposals and 2 of 30 hidden ones. So the repo presents the approval step as the result, not the email reading.

**Limits.** English synthetic emails only. The rules are not a language model, and the model path is not measured. The simulated reviewer never errs, so this does not measure real people. No live CRM or mailbox, no login.

**In one line for a CV:** Designed a human-approval step for automated CRM updates, built with AI coding agents: in a simulation with an ideal reviewer, 0 wrong writes, against 28 of 34 if drafts were applied directly.

## Po polsku

**Problem.** Gdy automat wpisuje dane prosto do CRM, źle zrozumiany mail staje się błędnym wpisem o kliencie.

**Rozwiązanie.** Program proponuje zmianę z cytatami z maila. Człowiek poprawia, odrzuca albo zatwierdza konkretną wersję. Tylko ta wersja jest zapisywana, razem z wpisem w dzienniku.

**Zmierzony wynik.** Na 40 zmyślonych przypadkach testowych zapis wszystkich propozycji bez kontroli dałby błędne dane w 28 z 34 przypadków. Z symulowanym recenzentem, który zna odpowiedzi: 20 poprawnych zapisów, 0 błędnych i 0 zmian bez zgody (`make eval`). Na ukrytym zbiorze 40 przypadków: 28 z 32, potem 0 i 0 (`make eval-holdout`).

**Co zmienił pomiar.** Proste reguły wypełniły poprawnie wszystkie pięć pól tylko w 3 z 30 propozycji testowych i 2 z 30 ukrytych. Dlatego repo pokazuje jako wynik krok zatwierdzania, a nie czytanie maili.

**Ograniczenia.** Tylko angielskie, zmyślone maile. Reguły to nie model językowy, a tryb z modelem nie jest zmierzony. Symulowany recenzent się nie myli, więc to nie jest pomiar pracy ludzi. Brak połączenia z prawdziwym CRM i skrzynką, brak logowania.

**Jedno zdanie do CV:** Zaprojektowanie kroku zatwierdzania zmian w CRM przez człowieka, zbudowanego z agentami AI: w symulacji z bezbłędnym recenzentem 0 błędnych zapisów, wobec 28 z 34 przy zapisie bez kontroli.
