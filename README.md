# EnerAgent: A Five-Agent EnergyPlus IDF Auto-Optimization Workflow

EnerAgent is a Python/Streamlit project for building energy optimization. It accepts an EnergyPlus IDF building model and an EPW weather file, uses an LLM to generate optimization proposals, modifies the IDF under knowledge-base and physical-rule constraints, and runs EnergyPlus to validate the changes. The system can execute multiple workflows in parallel and produce logs, modified IDFs, EnergyPlus results, and plots.

## 1. Overall System Logic

One complete run is coordinated by five agents:

```text
Input: IDF + EPW + API Key (IDD is provided by the EnergyPlus installation)
              |
              v
      Simulation Agent -- Round 0: baseline simulation and energy metric extraction
              |
              +---------------> Climate Agent
              |                 Parses the climate and identifies heating/cooling dominance
              |
              +---------------> Context Agent
              |                 Aggregates history, field frequency, realized savings, and target gaps
              |
              v
        Decision Agent -- Combines knowledge, context, and prompts; calls the LLM for a plan
              |
              v
      Optimization Agent -- Validates objects, fields, values, and physical constraints; modifies the IDF
              |
              v
      Simulation Agent -- Re-simulates the modified IDF and extracts metrics
              |
              v
      Update history, best result, frequencies, and effectiveness --> Early stop check --> Next round or finish
```

Round `0` is always the baseline simulation of the original IDF. Rounds `1...N` generate proposals, modify the IDF, and re-run the simulation. Multiple workflows execute in parallel through a thread pool; each workflow maintains its own current IDF, iteration history, best result, and output directory. The global best result is summarized after all workflows finish.

### 1.1 Simulation Agent

Location: `src/eneragent/agent/simulation/`

- Locates and invokes EnergyPlus 24.2.
- Creates a separate simulation directory for each workflow and iteration.
- Ensures that the IDF requests SQLite and tabular outputs.
- Extracts total energy use, EUI, cooling energy use, and heating energy use from `eplusout.sql`.
- Manages temporary run directories and stable result directories.

### 1.2 Climate Agent

Location: `src/eneragent/agent/climate/`

- Parses the selected EPW file to create climate context.
- Determines whether the building is “heating-dominated,” “cooling-dominated,” or “balanced” based on the baseline heating/cooling energy ratio.
- Provides climate and heating/cooling load constraints to the Decision Agent.

Here, “building mode” means the heating/cooling load pattern, not a building-use category such as hospital, school, or office.

### 1.3 Context Agent

Location: `src/eneragent/agent/context/`

- Aggregates iteration history, field modification history, and the previous round's fields.
- Counts object and field usage frequencies.
- Records realized energy savings after modifications to create effectiveness context.
- Calculates the current savings rate and target gap in target mode.

### 1.4 Decision Agent

Location: `src/eneragent/agent/decision/`

- Retrieves available objects, fields, ranges, and current values from the IDD and knowledge base.
- Combines climate, heating/cooling mode, historical effectiveness, target gaps, and field constraints into the applicable prompt.
- Calls OpenRouter using the OpenAI SDK to generate a structured optimization plan.
- Parses and validates the plan and repairs its format when necessary.
- Falls back to the original default proposal logic when the LLM does not return an executable plan.

### 1.5 Optimization Agent

Location: `src/eneragent/agent/optimization/`

- Validates object types, field names, object selectors, value expressions, and modification methods.
- Applies physical-range, temperature, HVAC, keyword, Method-field, and conflict rules.
- Applies validated proposals to the current IDF and saves the resulting IDF.
- Maintains field locks, field modification history, and the actual modifications made in the current round.

## 2. Project Structure

```text
LLM-IDf-EnergyPlus-WorkFlow-main/
├─ main.py                         Five-agent workflow framework
├─ streamlit_app.py                Single Streamlit application entry point
├─ pyproject.toml                  Python package, dependencies, pytest, and Ruff configuration
├─ .env.example                    Local configuration example and EnergyPlus location guidance
├─ .gitignore                      Excludes secrets, weather, models, and run results
├─ src/eneragent/
│  ├─ config.py                    Web defaults, paths, mode names, and public configuration dataclasses
│  ├─ models.py                    Shared data models
│  ├─ exceptions.py                Project exception types
│  ├─ agent/
│  │  ├─ simulation/
│  │  │  ├─ agent.py               Simulation Agent composition entry point
│  │  │  ├─ runner.py              EnergyPlus location, execution, and result updates
│  │  │  ├─ metrics.py             SQL energy-metric extraction
│  │  │  ├─ rules.py               Simulation timeout, copy, and cleanup rules
│  │  │  └─ models.py              Simulation domain data models
│  │  ├─ climate/
│  │  │  ├─ agent.py               Climate Agent composition entry point
│  │  │  ├─ epw_parser.py          EPW weather parsing
│  │  │  ├─ building_mode.py       Heating/cooling dominance and safeguards
│  │  │  ├─ prompts.py             Climate Agent-specific prompt text
│  │  │  └─ models.py              Climate domain data models
│  │  ├─ context/
│  │  │  ├─ agent.py               Context Agent composition entry point
│  │  │  ├─ history.py             Iteration history and target gaps
│  │  │  ├─ effectiveness.py       Modification effectiveness tracking
│  │  │  ├─ frequency.py           Object/field frequency statistics
│  │  │  ├─ prompts.py             Context Agent-specific context text
│  │  │  └─ models.py              Context domain data models
│  │  ├─ decision/
│  │  │  ├─ agent.py               Decision Agent main logic and LLM calls
│  │  │  ├─ plan_parser.py         LLM plan parsing
│  │  │  ├─ plan_validator.py      Plan structure and content validation
│  │  │  ├─ plan_repair.py         Plan repair process
│  │  │  ├─ fallback.py            Original default proposal logic
│  │  │  ├─ models.py              Decision domain data models
│  │  │  └─ prompts/               System, user, mode, retry, and repair prompts
│  │  └─ optimization/
│  │     ├─ agent.py               Optimization Agent composition entry point
│  │     ├─ modifier.py            IDF object lookup, field modification, and file saving
│  │     ├─ expressions.py         Numeric and expression evaluation
│  │     ├─ field_validator.py     Field existence and editability validation
│  │     ├─ models.py              Optimization domain data models
│  │     └─ rules/                 Physical, temperature, HVAC, keyword, Method, and conflict rules
│  ├─ workflow/
│  │  ├─ state.py                  Per-workflow and global-best state
│  │  ├─ parallel.py               Thread-pool scheduling and final aggregation
│  │  ├─ early_stop.py             Target/convergence early-stop logic
│  │  └─ events.py                 Workflow event data
│  ├─ knowledge/
│  │  ├─ service.py                Unified knowledge service and prompt context assembly
│  │  ├─ idd_parser.py             IDD object/field parsing
│  │  ├─ field_catalog.py          Field catalog and candidate field organization
│  │  ├─ value_rules.py            Value-domain and knowledge rules
│  │  └─ models.py                 Knowledge-base data models
│  ├─ libs/mappings/
│  │  ├─ registry.py               Unified mapping registration and lookup
│  │  ├─ object_keywords.py        Semantic-to-EnergyPlus object mappings
│  │  ├─ field_keywords.py         Semantic-to-field mappings
│  │  ├─ field_semantics.py        Field meanings and related concepts
│  │  └─ intent_rules.py           User intent and candidate rules
│  ├─ reporting/
│  │  ├─ plots.py                  Per-workflow and parallel energy plots
│  │  └─ summaries.py              Per-round and final text summaries
│  ├─ logging/
│  │  ├─ setup.py                  Main and workflow log initialization
│  │  └─ workflow_handler.py       Thread log attribution and handling
│  └─ web/
│     ├─ app.py                    Streamlit entry point and run configuration form
│     ├─ runner.py                 Web background execution and log collection
│     ├─ snapshot.py               Web run snapshot generation and loading
│     ├─ state.py                  Streamlit session state management
│     ├─ views.py                  Workflow detail and summary views
│     ├─ charts.py                 Page plots and image export
│     └─ styles.py                 Page CSS styles
└─ tests/
   ├─ characterization/            Legacy prompt, mapping, structure, and method coverage
   ├─ unit/                        Agent, initialization, and Web snapshot unit tests
   └─ integration/                 Entry-point and module import integration tests
```

## 3. Prerequisites

### 3.1 Software Requirements

- Windows.
- Python `3.11` or later.
- EnergyPlus `24.2`. The program first checks `EnergyPlusV24-2-0/energyplus.exe` under each disk root, then checks the system `PATH`.
- An OpenRouter API key for `openai/gpt-5.4`.

The IDF and EnergyPlus major version should match. The program uses `Energy+.idd` from the automatically located EnergyPlus installation directory.

### 3.2 Input File Layout

Prepare the following files for the target task. They are excluded by `.gitignore` and will not be committed to Git:

```text
Project root/
├─ api_key.txt
├─ in_v24.2.idf
└─ weather/
   ├─ Beijing.epw
   ├─ Shanghai.epw
   └─ Chicago.epw
```

`api_key.txt` is used only when running `main.py` directly. It should contain only the API key itself, with no variable name, quotation marks, or explanatory text. Do not commit this file. When using the Web UI, enter the API key directly on the page; it is not written to the run directory.

`.env.example` describes the current local configuration approach. The project does not currently read a `.env` file automatically.

### 3.3 Install Dependencies

Open PowerShell in the project root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

If you only need to run the project and not the tests:

```powershell
python -m pip install -e .
```

## 4. Usage

### 4.1 Run `main.py` Directly

Configure the IDF, API key file, EPW weather file, optimization mode, number of workflows, maximum iterations, and target savings in the “Direct single-run configuration” section at the top of `main.py`, then run:

```powershell
python .\main.py
```

Each run creates an independent directory under `Results/` and does not overwrite previous results. The city name is automatically extracted from the EPW filename in `WEATHER_PATH`.

- Convergence early-stop mode: `<timestamp>-<city>-convergence-<workflow-count>-<max-iterations>`
- Savings-target mode: `<timestamp>-<city>-target-<workflow-count>-<target-savings>`

For example:

```text
Results/
├─ 20260830_153045_123456-Wuhan-convergence-1-50/
│  ├─ optimization_logs_parallel/
│  ├─ optimization_results_parallel/
│  └─ optimization_plot_parallel/
└─ 20260830_164500_654321-Wuhan-target-1-30/
   ├─ optimization_logs_parallel/
   ├─ optimization_results_parallel/
   └─ optimization_plot_parallel/
```

### 4.2 Streamlit Web UI

Start the app:

```powershell
python -m streamlit run .\streamlit_app.py
```

Open the address printed by Streamlit in a browser, then use “Run Configuration and Instructions”:

1. Upload the `.idf` file to optimize.
2. Upload a matching `.epw` weather file.
3. Enter the API key at the top of the page.
4. Select “Savings Target Mode” or “Convergence Early Stop Mode.”
5. Set the maximum number of optimization iterations.
6. Set the number of parallel workflows.
7. In target mode, set the target maximum savings percentage.
8. Click “Start Parallel Optimization and Visualization.”

The Web UI uses its own run directory and does not write to `Results/`. Run timestamps include microseconds, so repeated runs within the same minute do not overwrite earlier results:

```text
web/<YYYYMMDD_HHMMSS_microseconds>/
├─ uploads/                       Uploaded IDF and EPW files
├─ optimization_logs_web/         Logs
├─ optimization_results_web/      Per-workflow, per-round simulation results and modified IDFs
├─ optimization_plot_web/         Plots
└─ dashboard_snapshot.json        Live status snapshot
```

## 5. Selecting and Adjusting Early-Stop Modes

| Mode | `optimization_mode` | Stop condition |
|---|---|---|
| Savings-target mode | `target` | Stop after the target total savings percentage is reached; default target: 50% |
| Convergence early-stop mode | `convergence` | Stop when savings-rate changes over a configured number of recent rounds are sufficiently small |

Default workflow configuration:

```python
early_stop_enabled = True
target_saving_pct = 50.0
early_stop_min_iterations = 2
convergence_patience = 5
convergence_min_delta_pct = 0.5
max_iterations_cap = 50
```

- `early_stop_min_iterations`: Early stopping is not evaluated until this history length is reached. The history includes round 0.
- `convergence_patience`: Number of consecutive savings-rate changes observed when constructing the workflow.
- `convergence_min_delta_pct`: Maximum absolute savings-rate change allowed for each observation, in percentage points.
- `max_iterations_cap`: Maximum number of optimization rounds, excluding the round-0 baseline simulation.

### 5.1 Target Mode

Select “Savings Target Mode” in the Web UI and enter the target. In Python:

```python
optimizer = EnergyPlusWorkflow(..., optimization_mode="target", target_saving_pct=30.0)
optimizer.max_iterations_cap = 40
optimizer.run_optimization_loop()
```

### 5.2 Convergence Mode

```python
optimizer = EnergyPlusWorkflow(
    ...,
    optimization_mode="convergence",
    convergence_patience=5,
    convergence_min_delta_pct=0.5,
)
optimizer.run_optimization_loop(max_iterations=40)
```

The current convergence definition requires every absolute savings-rate change in the latest `convergence_patience` observations to be no greater than `convergence_min_delta_pct` percentage points.

### 5.3 Disable Early Stopping and Run a Fixed Number of Rounds

```python
optimizer = EnergyPlusWorkflow(..., optimization_mode="convergence")
optimizer.early_stop_enabled = False
optimizer.run_optimization_loop(max_iterations=20)
```

Each workflow will run 20 optimization rounds unless it is interrupted by a simulation, data, or plan error. The Web UI does not currently provide an option to disable early stopping completely; call the workflow directly from Python when needed.

## 6. Output Results

Both direct `main.py` runs and the Web UI save logs, simulation results, and plots, but the run root and additional files differ:

- `main.py`: Saved under `Results/<timestamp-city-mode-workflow-count-mode-parameter>/`, with an independent save for each run.
- Web UI: Saved under `web/<YYYYMMDD_HHMMSS_microseconds>/`, with additional `uploads/` and `dashboard_snapshot.json` files.

### `optimization_logs_*`

Contains the main log and per-workflow logs, including each round's status, LLM plan, parameter modifications, energy use, early-stop reason, execution time, and object/field frequencies.

### `optimization_results_*`

Organizes results by `workflow_1`, `workflow_2`, and so on, and organizes each round under `initial_baseline`, `iteration_1`, and similar directory names. It includes EnergyPlus artifacts, SQLite results, and modified IDFs.

### `optimization_plot_*`

Contains per-workflow energy-use plots and parallel-workflow comparison plots. Every generated image is saved as both a `.png` file and a `.svg` file with the same base name.
