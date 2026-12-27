- A date, a heading or a short last line is no longer scored as a steeply
  sloping line (vahini-web#479). The outline the reader draws around one or
  two words leans with the letters: on the benchmark pages 13 of 190 lines
  had one, a median 2.2 degrees off their page's full lines and up to 38,
  against 0.25 for the full lines. That angle counted as the line's slope
  in Baseline Alignment, Line Straightness and Vertical Alignment, moved
  the page tilt taken off every other line and the margin, and was the
  line drawn as the steepest. An outline under three times as long as it
  is thick (`LINE_SHAPE`, the limit `line_band` already used) is now left
  out of all of these through one function, `geometry.line_angles`; a page
  with nothing longer keeps every outline, as before. Two benchmark pages
  move, both with "day" alone on a level line: UPV_W21 Baseline Alignment
  7.6 to 9.5 and overall 74 to 79, UPV_W30 8.1 to 9.6 and 75 to 80.
