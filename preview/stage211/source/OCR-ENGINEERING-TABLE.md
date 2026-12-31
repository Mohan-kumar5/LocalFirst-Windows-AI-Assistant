# Stage154 local engineering OCR table

After explicitly reading a selected window or cropped region, choose Explain readings locally. For a table, label the columns exactly as shown below and number 2–16 rows sequentially. Unsigned decimals only. The original OCR text remains visible; the calculation is purely local and historical, not independently measured.

ROW VOLTAGE V CURRENT A POWER W
1 24 2 48
2 12 3 35
3 24 0 0

The assistant computes conditional steady DC P=VI per row and ohmic R=V/I when nonzero, detects displayed-power mismatch (strict arithmetic, not tolerance/rounding), and refuses ambiguous units, duplicate/reordered/missing row IDs, instructions, missing cells, and numbers outside limits. It never assumes topology or totals. No provider, network, extra capture or history. This is not a measurement system or equipment safety diagnosis.
