- Fixed: a ruled page is measured against its printed lines when the
  photo is not level. One degree was enough to lose them: of 12 test
  pages with four-line ruling, 11 were recognised level and none turned
  by one degree; now 11 in both cases. Pieces of tilted rules are no
  longer sent to be read as missed writing, which used up the reads
  meant for missed lines (vahini-web#488).
