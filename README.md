# one-file

One small file that is a photo, a résumé, a website, a Word document, a ZIP
archive and a Python program at the same time. Which one you get depends only
on the file extension.

[`example.jpg`](example.jpg) is a 27 KB example built from the placeholder
inputs in [`example/`](example).

| Rename `example.jpg` to | What opens |
|---|---|
| `example.jpg` | a photo |
| `example.pdf` | a one-page résumé |
| `example.html` | a personal website (it shows the photo by loading itself as an image) |
| `example.docx` | the résumé as a Word document |
| `example.zip` | the source that built the file |

And without renaming:

```bash
python3 example.jpg
```

prints the résumé in the terminal, and

```bash
python3 example.jpg rebuild
```

pulls the photo and source back out of the file and rebuilds it, byte for byte.

## Make your own

No dependencies, just Python 3.

```bash
python3 build.py photo.jpg resume.txt site.html -o me.jpg
```

- `photo.jpg` is any JPEG.
- `resume.txt` is plain text with light markup: `# Name`, `= Tagline`,
  `> contact · contact`, `## Section`, `Role | Company | Dates`, `- bullet`,
  `**bold**`. See [`example/resume.txt`](example/resume.txt).
- `site.html` is a single self-contained page. See
  [`example/site.html`](example/site.html).

Everything in `example/` is placeholder content. Swap in your own.

## How it works

Each format looks for its signature in a different place, so they can share
one file:

- **JPEG** readers start at the first bytes. The file opens with a normal JPEG
  header, then a JPEG comment segment, then the image data.
- **HTML** parsers ignore junk. The JPEG comment holds a few tags that hide the
  binary bytes inside an HTML comment, which closes just before the site.
- **PDF** readers search the first kilobyte for `%PDF-`. That header also
  sits in the JPEG comment, and the first PDF object swallows the image data.
- **ZIP** readers start from the end. The archive is the last thing in the
  file, and the PDF trailer is tucked into the ZIP's comment field.
- **DOCX** is a ZIP with particular files inside, so the archive carries them.
- **Python** runs any ZIP that contains `__main__.py`.

[`build.py`](build.py) writes the PDF and DOCX by hand and has comments on the
details.

## What has been tested

Checked on macOS: Quick Look (JPEG, PDF, DOCX), Chromium (HTML, PDF),
`unzip`, and Python 3.14.

Not yet tested: Adobe Acrobat (known to be strict about data before the PDF
header), Microsoft Word, Pages, Safari, Firefox, Windows and phones. Issues
and fixes are welcome.

## Prior art

Polyglot files are an old trick. Ange Albertini's work in PoC||GTFO is the
reference, and there are PDF/ZIP résumés and multi-format files that go
further than this one. This is a small, readable take aimed at one use: a
single file you can send as your photo, résumé or portfolio.

## License

MIT. See [`LICENSE`](LICENSE).
