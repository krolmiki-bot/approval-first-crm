# Approval-first CRM: case study

**Problem.** If an automated draft goes straight into the CRM, a misread email becomes a wrong customer record.

**Solution.** The tool proposes a change with quotes from the email. A person corrects, rejects or approves one specific version. Only that version is written, together with its audit log entry.

**Measured result.** The test set has 40 synthetic cases, and in 34 of them the rules produced a draft. Applying every draft unchecked would have left a wrong or incomplete record in 28 of the 34, mostly because the draft missed a field. With a simulated reviewer who knows the answers: 20 correct writes, 0 wrong ones and 0 changes without approval (`make eval`). On a hidden set of 40 cases: 28 of 32 unchecked, then 0 wrong writes and 0 without approval (`make eval-holdout`).

**What a measurement changed.** The simple rules got all five fields right in only 3 of 30 test proposals and 2 of 30 hidden ones, and in each of these the right answer for one field was “unknown”. So the repo presents the approval step as the result, not the email reading.

**Limits.** English synthetic emails only. The rules are not a language model, and the model path is not measured. The simulated reviewer never errs, so this does not measure real people. No live CRM or mailbox, no login.

**In one line for a CV:** Defined the requirements for a human-approval step for automated CRM updates and accepted the result, built by AI coding agents: a record changes only after a person approves that exact version; in a synthetic test, 28 of 34 rule-based drafts would have left a wrong or incomplete record if applied unchecked.

## Po polsku

**Problem.** Gdy automat wpisuje dane prosto do CRM, źle zrozumiany mail staje się błędnym wpisem o kliencie.

**Rozwiązanie.** Program proponuje zmianę z cytatami z maila. Człowiek poprawia, odrzuca albo zatwierdza konkretną wersję. Tylko ta wersja jest zapisywana, razem z wpisem w dzienniku.

**Zmierzony wynik.** Zbiór testowy ma 40 zmyślonych przypadków, a w 34 z nich reguły przygotowały propozycję. Zapis bez kontroli zostawiłby błędny lub niepełny rekord w 28 z 34, najczęściej dlatego, że propozycja pominęła pole. Z symulowanym recenzentem, który zna odpowiedzi: 20 poprawnych zapisów, 0 błędnych i 0 zmian bez zgody (`make eval`). Na ukrytym zbiorze 40 przypadków: 28 z 32 bez kontroli, potem 0 błędnych zapisów i 0 bez zgody (`make eval-holdout`).

**Co zmienił pomiar.** Proste reguły miały dobrze wszystkie pięć pól tylko w 3 z 30 propozycji testowych i 2 z 30 ukrytych, a w każdej z nich jedno pole słusznie zostało oznaczone jako nieznane. Dlatego repo pokazuje jako wynik krok zatwierdzania, a nie czytanie maili.

**Ograniczenia.** Tylko angielskie, zmyślone maile. Reguły to nie model językowy, a tryb z modelem nie jest zmierzony. Symulowany recenzent się nie myli, więc to nie jest pomiar pracy ludzi. Brak połączenia z prawdziwym CRM i skrzynką, brak logowania.

**Jedno zdanie do CV:** Określenie wymagań i odbiór kroku zatwierdzania zmian w CRM przez człowieka, zbudowanego przez agentów AI: wpis zmienia się dopiero po zatwierdzeniu konkretnej wersji; w teście na zmyślonych danych 28 z 34 propozycji z prostych reguł zostawiłoby bez kontroli błędny lub niepełny rekord.
