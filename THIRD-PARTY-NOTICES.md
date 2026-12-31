# Third-party notices

Housestaff Hub is under the [MIT license](LICENSE). This repository contains no code of
others; building it installs the packages below, each under its own license. None of them is
under the GPL, AGPL, LGPL, SSPL or a non-commercial license. Last reviewed 2026-12-31.

**Where the full notices are**

- Python packages: in the image, in `/usr/local/lib/python3.12/site-packages/*.dist-info/`,
  with those of the libraries inside them. Those of `onnxruntime` are in
  `site-packages/onnxruntime/` instead. `tokenizers` brings none; see
  [its repository](https://github.com/huggingface/tokenizers/blob/main/LICENSE).
- Web page: `/licenses.txt` on every install, written by the build.

If you pass on a built image, leave these files in it.

## Python packages (`api/requirements.lock`)

| License | Packages |
| --- | --- |
| MIT | alembic, annotated-doc, annotated-types, anyio, argon2-cffi, argon2-cffi-bindings, charset-normalizer, fastapi, filelock, h11, httptools, loguru, Mako, mmh3, onnxruntime, py_rust_stemmers, pydantic, pydantic-settings, pydantic_core, PyJWT, PyYAML, RapidFuzz, SQLAlchemy, truststore, typing-inspection, urllib3, watchfiles |
| MIT-0 | cffi |
| MIT-CMU | pillow |
| MIT and PSF-2.0 | greenlet |
| MIT or Apache-2.0 | sniffio, uvloop |
| BSD-3-Clause | click, fsspec, httpcore, httpcore2, httpx, httpx2, idna, MarkupSafe, numpy, protobuf, pycparser, pypdf, python-dotenv, starlette, uvicorn, websockets |
| BSD-3-Clause and Apache-2.0 | pypdfium2, with PDFium |
| BSD-2-Clause or Apache-2.0 | packaging |
| Apache-2.0 | fastembed, flatbuffers, hf-xet, huggingface_hub, opentelemetry-api, python-multipart, requests, tokenizers, tzdata |
| PSF-2.0 | typing_extensions |
| MPL-2.0 | certifi |
| MPL-2.0 and MIT | tqdm |

Worth knowing:

- **MPL-2.0** (`certifi`, parts of `tqdm`, and Eigen inside `onnxruntime`) asks only that
  changes to those files themselves are published. They are used unchanged.
- `numpy` contains the GCC runtime library, whose GPL has an exception for exactly this use.
- `pillow` and `pypdfium2` contain FreeType, used under the FreeType License, not the GPL.
- `fastembed` can download other search models, some for non-commercial use only. The app
  uses the one below; check the license before you change `EMBEDDING_MODEL`.

## Web page (`frontend/package-lock.json`)

| License | Packages |
| --- | --- |
| MIT | @dnd-kit (accessibility, core, sortable, utilities), @tanstack (query-core, react-query), cookie, js-tokens, loose-envify, react, react-dom, react-router, react-router-dom, scheduler, set-cookie-parser, tailwindcss (its base styles) |
| ISC, and MIT for the icons from Feather | lucide-react |
| 0BSD | tslib |
| OFL-1.1 | Inter, the font (@fontsource-variable/inter) |

## Search model

[bge-small-en-v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5) by BAAI, MIT, in the
[ONNX version by Qdrant](https://huggingface.co/Qdrant/bge-small-en-v1.5-onnx-Q), MIT. The
image build downloads it.

## Only for building and testing

pytest, iniconfig and pluggy (MIT) and Pygments (BSD-2-Clause); Vite, PostCSS, Autoprefixer
and what they need (MIT, ISC, BSD-3-Clause, Apache-2.0, and CC-BY-4.0 for the browser data of
`caniuse-lite`). None of them is in the image.

The image is built on the official `python:3.12-slim`, which has Python (PSF-2.0) and Debian
packages, some of them under the GPL. They are separate programs, with their licenses in
`/usr/share/doc/`.
