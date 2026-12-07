# Contributing

Thanks for helping improve AirScriber.
Bug reports, feature ideas, documentation fixes and code are all welcome.

## Report a bug

Open an issue on GitHub with these details:

- your operating system and Python version
- your GPU, or a note that you run on the CPU
- the steps that lead to the problem
- the relevant lines from `data/logs/airscriber.log`

Remove any personal details from logs before you post them.
Logs can contain your file paths and your radar center.

## Set up a development copy

```bash
git clone https://github.com/jeremyriel/airscriber.git
cd airscriber
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt     # Windows
.venv/Scripts/python -m pytest -q
.venv/bin/pip install -r requirements.txt         # macOS and Linux
.venv/bin/python -m pytest -q
```

Run the app in demo mode to test changes without a radio:

```bash
python -m airscriber --demo
```

## Before you open a pull request

1. Run the tests with `python -m pytest -q`.
2. Run the style check on any docs you touched with `python tools/style_lint.py`.
3. Keep each pull request focused on one change.

## Code style

- Python 3.11 or newer with type hints where they help.
- Code must run on Windows, macOS and Linux. Guard platform-specific calls with `sys.platform` checks.
- Keep functions small and name them for what they return or do.
- The web UI uses plain HTML, CSS and JavaScript with no build step.
- New settings go in `config.toml` with a comment and in `docs/configuration.md`.

## Writing style for docs

AirScriber docs follow a plain house style.
`tools/style_lint.py` checks most of it.

- Write one main clause per sentence.
- Skip em dashes, en dashes and semicolons.
- Start no paragraph, list item or table cell in bold.
- State what something is or does in positive terms.

## Screenshots

Use demo mode for every screenshot.
Real recordings and real locations must stay out of the repository.
`tools/capture/capture.py` rebuilds the full set. See [docs/synthetic-data.md](docs/synthetic-data.md).

## License

Contributions are released under the [MIT License](LICENSE).
