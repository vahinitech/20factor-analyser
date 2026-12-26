- Pihu's tour of the report no longer takes the page away or holds back
  "How was the report?" (vahini-web#472). On a phone Print sits under the
  report, about five screens down. On a first report the tour scrolled the
  page there 1.2 seconds after the report appeared, then stayed open until
  Skip or Done, and the question waits while the tour is open, so most first
  reports were never asked. Now the tour starts on the report only where
  Print is already on screen; on a phone it waits until the visitor has
  scrolled to Print. Any tour ends when the visitor moves on (a click
  somewhere else on the page, or the lit button scrolled off the screen),
  and a stop nobody answers for twenty seconds steps aside for the question.
  `tests/pihu-guide.mjs` and `tests/report-feedback.mjs` cover a first
  report on a phone and on a computer.
