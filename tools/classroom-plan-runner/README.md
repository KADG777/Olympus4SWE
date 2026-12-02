# Classroom TaskPlan execution

This tool runs the campus waitlist exercise against a fresh, isolated Ariadne database. It uses a fixed Python implementation and executes real tests without model credentials.

## Run

```bash
uv sync --locked
uv run python tools/classroom-plan-runner/server.py
```

Open [the classroom runner](http://127.0.0.1:8776/showcase). The preloaded draft adds T03 as a dependency of T04. You can use this draft or paste the JSON exported by the workbench's task plan editor for the linked sample.

1. Run the preview tests.
2. Apply the passing draft to a task plan.
3. Approve and execute the saved plan.
4. Open the new Ariadne run to view task states and delivery evidence.

To demonstrate validation, change the draft to remove T04 from T06's dependencies. The checker reports which artifact is missing.

## Execution boundaries

- The listener is bound to loopback and runs only the bundled task implementations and test commands.
- The preview receipt binds the tested change set to its TaskPlan hash. Applying it creates a separate run with the same hash and deduplicates identical applications.
- The runner uses the stored plan, regular plan approval and promotion, the DAG dispatch helper, and task leases from the existing control plane. Passing checks produce real delivery receipts with individual logs.
- State, workspaces, and logs live under `.olympus/classroom-plan-runner/`. Set `OLYMPUS_CLASSROOM_STATE_DIR` to choose another directory. Use `--port` to choose another loopback port.
- Task objectives and repair limits are saved as part of the plan. This fixed exercise validates ordering and runs its predefined files and tests.
