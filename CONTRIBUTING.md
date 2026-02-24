# Contributing to Pocket Flow

Thank you for your interest in contributing to Pocket Flow! This guide covers everything you need to get started with local development.

## Table of Contents

- [Prerequisites](#prerequisites)
- [Installing uv](#installing-uv)
- [Local Development Setup](#local-development-setup)
- [Project Structure](#project-structure)
- [Running Tests](#running-tests)
- [Linting and Code Style](#linting-and-code-style)
- [Working with Cookbook Examples](#working-with-cookbook-examples)
- [Submitting Changes](#submitting-changes)
- [Reporting Issues](#reporting-issues)

## Prerequisites

- **Python 3.10 or higher** (some cookbook examples use packages like `fastmcp` and `pydantic>=2.0` which require Python 3.10+)
- Git
- Package manager: [uv](https://docs.astral.sh/uv/) (recommended) or pip

## Installing uv

We strongly recommend using [uv](https://docs.astral.sh/uv/) for package management. It's significantly faster than pip and handles virtual environments automatically.

```bash
# macOS/Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# Windows
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"

# Or via pip (if you prefer)
pip install uv
```

## Local Development Setup

1. **Fork and clone the repository:**

   ```bash
   git clone https://github.com/<your-username>/PocketFlow.git
   cd PocketFlow
   ```

2. **Create and activate a virtual environment:**

   **Option A: Using uv (Recommended)**
   ```bash
   uv venv
   source .venv/bin/activate  # On Windows: .venv\Scripts\activate
   ```

   **Option B: Using pip**
   ```bash
   python3 -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

3. **Install the package in development (editable) mode:**

   **Option A: Using uv (Recommended)**
   ```bash
   uv pip install -e .
   ```

   **Option B: Using pip**
   ```bash
   pip install -e .
   ```

   This installs `pocketflow` from the local source so that any changes you make to the code are immediately reflected without reinstalling.

4. **Verify the installation:**

   ```bash
   python -c "from pocketflow import Node, Flow; print('PocketFlow installed successfully')"
   ```

## Project Structure

```
PocketFlow/
├── pocketflow/
│   └── __init__.py        # The entire framework (~100 lines)
├── tests/                 # Unit tests
│   ├── test_flow_basic.py
│   ├── test_flow_composition.py
│   ├── test_batch_node.py
│   ├── test_batch_flow.py
│   ├── test_fall_back.py
│   ├── test_async_flow.py
│   ├── test_async_batch_node.py
│   ├── test_async_batch_flow.py
│   ├── test_async_parallel_batch_node.py
│   └── test_async_parallel_batch_flow.py
├── cookbook/               # Example applications and tutorials
├── setup.py               # Package configuration
├── LICENSE                 # MIT License
└── README.md
```

- **`pocketflow/__init__.py`** -- The core framework. All classes (`Node`, `BatchNode`, `Flow`, `BatchFlow`, and their async variants) live in this single file.
- **`tests/`** -- Unit tests using Python's built-in `unittest` framework.
- **`cookbook/`** -- Standalone example projects. Each subdirectory is an independent application with its own `README.md` and `requirements.txt`.

## Running Tests

Tests are written with Python's standard `unittest` module. You can run them with either `unittest` or `pytest`.

**Using unittest (no extra dependencies):**

```bash
python -m unittest discover tests
```

**Using pytest (if installed):**

```bash
uv pip install pytest   # or: pip install pytest
pytest tests/
```

**Run a specific test file:**

```bash
python -m unittest tests/test_flow_basic.py
# or
pytest tests/test_flow_basic.py
```

**Run a specific test case:**

```bash
python -m unittest tests.test_flow_basic.TestFlowBasic.test_sequence_with_rshift
# or
pytest tests/test_flow_basic.py::TestFlowBasic::test_sequence_with_rshift
```

All tests should pass before you submit a pull request.

## Linting and Code Style

The project does not currently enforce a specific linter configuration. To keep contributions consistent:

- Follow [PEP 8](https://peps.python.org/pep-0008/) conventions for any new code.
- Keep the core framework (`pocketflow/__init__.py`) minimal. The compact formatting in that file is intentional to maintain the ~100-line constraint.
- For code outside the core (tests, cookbook examples), use standard Python formatting with clear variable names and docstrings where helpful.

You can optionally run a linter locally to catch issues before submitting:

```bash
uv pip install flake8   # or: pip install flake8
flake8 pocketflow/ tests/ --max-line-length 120 --ignore E701,E702,E303,E501
```

The `--ignore` flags account for the intentional compact style used in the core framework file. For new test or cookbook code, standard PEP 8 applies.

## Working with Cookbook Examples

Each cookbook example is a self-contained project under `cookbook/`.

### Running an existing example

Existing examples use `requirements.txt` files for dependency management.

1. Navigate to the example directory:

   ```bash
   cd cookbook/pocketflow-agent
   ```

2. Create a virtual environment and install dependencies:

   **Using uv (Recommended):**
   ```bash
   uv venv
   source .venv/bin/activate  # On Windows: .venv\Scripts\activate
   uv pip install -r requirements.txt
   ```

   **Using pip:**
   ```bash
   python3 -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   pip install -r requirements.txt
   ```

3. Follow the example's `README.md` for specific instructions (e.g., setting API keys in a `.env` file).

4. Run the example:

   ```bash
   python main.py
   ```

### Adding a new cookbook example

For new examples, use uv to manage dependencies:

1. **Create the example directory:**

   ```bash
   mkdir cookbook/pocketflow-my-example
   cd cookbook/pocketflow-my-example
   ```

2. **Initialize a uv project:**

   ```bash
   uv init --no-workspace
   ```

   This creates a `pyproject.toml` for your example.

3. **Add dependencies:**

   ```bash
   uv add pocketflow openai  # Add packages as needed
   ```

4. **Export a requirements.txt for compatibility:**

   ```bash
   uv pip compile pyproject.toml -o requirements.txt
   ```

   This ensures users without uv can still install dependencies with pip.

5. **Create the required files:**

   - `README.md` -- Description and usage instructions
   - `main.py` -- Entry point
   - `requirements.txt` -- Generated from step 4 (for pip compatibility)
   - `pyproject.toml` -- Created by uv (for uv users)

6. **Run your example:**

   ```bash
   uv run python main.py
   # or with activated venv:
   python main.py
   ```

This approach lets you develop with uv's speed while maintaining compatibility with pip for existing users.

## Submitting Changes

1. **Create a feature branch** from `main`:

   ```bash
   git checkout -b my-feature
   ```

2. **Make your changes.** Keep commits focused and well-described.

3. **Run the tests** to make sure nothing is broken:

   ```bash
   python -m unittest discover tests
   ```

4. **Push your branch** and open a pull request against `main`:

   ```bash
   git push origin my-feature
   ```

5. In your pull request description, explain what the change does and why.

## Reporting Issues

If you find a bug or have a feature request, please [open an issue](https://github.com/The-Pocket/PocketFlow/issues/new) on GitHub. Include:

- A clear description of the problem or suggestion.
- Steps to reproduce (for bugs).
- Your Python version and operating system.
