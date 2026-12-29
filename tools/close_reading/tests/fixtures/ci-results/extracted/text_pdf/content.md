<!-- S999#C001 -->
<!-- pages: 1 -->
# content.structured

<!-- S999#C001-P0001 -->
<!-- pages: 1 -->
Text-Layer Extraction Regression PaperFunnelRead fixture

<!-- S999#C001-P0002 -->
<!-- pages: 1 -->
1     AbstractThis synthetic paper exists only to exercise the text-layer PDF path. It is not a real publicationand contains no factual claims. The pipeline must preserve section order, paragraph boundaries,and stable anchors after extraction.

<!-- S999#C001-P0003 -->
<!-- pages: 1 -->
2     MethodA text-based PDF is generated from this LaTeX source with pdfLaTeX. A standard PDF textextractor converts the file to plain Markdown. The resulting Markdown is passed to the samebook normalizer used for EPUB and OCR output. Each paragraph should receive a uniqueanchor.

<!-- S999#C001-P0004 -->
<!-- pages: 1 -->
2.1   InstrumentationThe regression records chapter count, parent chunk count, and parent coverage. It also checksthat the JSON output validates against the published schema. No semantic quality is claimed.

<!-- S999#C001-P0005 -->
<!-- pages: 1 -->
3     ResultsThe text layer should be searchable and should not require OCR. Repeated extraction shouldproduce stable chapter and paragraph counts. If these properties fail, the PDF text path isbroken independently of the scanner path.

<!-- S999#C001-P0006 -->
<!-- pages: 1 -->
4     DiscussionThis fixture complements, but does not replace, tests on real PDFs. A real text-based publicationmay contain footnotes, columns, or embedded figures that this fixture does not model. Thosecases require separate review.

<!-- S999#C001-P0007 -->
<!-- pages: 1 -->
5     LimitationsThe fixture is written in English to avoid font dependencies. It verifies plumbing only. It doesnot prove that any particular PDF extractor handles all real-world layouts.
