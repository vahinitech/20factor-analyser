- Checking the same photo again no longer counts as a new check (#389). The page
  was compared with itself, said "about the same" and moved on to other
  exercises, so a tester trying each role thought the role did it. The report now
  repeats its first comparison and exercises, and "Your progress" says the photo
  was checked before. The browser knows it by its scores, which are always the
  same for the same photo; nothing new is stored, and Forget still deletes every
  stored report.
