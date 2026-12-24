# Development Rules

The rulebook for anyone, human or AI, writing code for MibPulse.

## General

- Use TypeScript in strict mode for the UI and type hints throughout Python.
- Reuse existing components and helpers. Do not duplicate logic.
- Keep functions small and names descriptive.
- Do not modify unrelated files.
- Do not add a dependency without saying why it is needed and checking its license.
- Pin dependency and image versions.

## Before Coding

- Read `MEMORY.md` first for the current state.
- Read `PRD.md`, `ARCHITECTURE.md`, `DESIGN.md`, `DECISIONS.md` and
  `SECURITY.md`.
- Do not change a recorded decision without approval.
- Work on one task from `TASKS.md` at a time and mark it when complete.
- Inspect the existing implementation and reuse it where possible.
- Make a plan for large changes and get it approved.
- Do not treat an item marked *(proposed)* as final. Ask first.
- If the documents disagree or are silent, ask. Do not guess.
- Do not build anything listed as out of scope in `PRD.md`.

## Backend

- Keep API views thin. Put business logic in each app's services.
- Change the database only through Django migrations.
- Web requests never talk to devices. They queue a job.
- Every device call has a timeout and a retry limit.
- A slow or dead device must not delay polling of others.
- Put vendor differences in driver files, not in `if vendor == ...` code.
- Handle 32-bit and 64-bit counter wraps and resets.
- A failed sync keeps the last good data.
- Store times in UTC.
- Handle errors explicitly. Never hide a failure.

## UI

- Follow `DESIGN.md` and use colour tokens, not raw values.
- Keep it responsive: phone, desktop and TV wallboard.
- Include loading, empty, error, success and connection-lost states.
- Support dark and light themes and full keyboard use.
- No business logic in components. Call the backend through `src/services`.
- Never show old data as healthy.

## Security

- Never put passwords, community strings, keys or tokens in source code, logs,
  errors or general API responses. Return a newly generated TOTP secret and
  recovery codes only once to the authenticated user during setup. Store device
  credentials and TOTP secrets encrypted.
- Validate all input on the server, even if the UI already checked it.
- Verify permissions and site scope on the server for every request.
- Treat SNMP strings, syslog text, traps and imported sheet rows as untrusted.
- Never build a shell or CLI command by joining unchecked text.
- Device changes need permission, confirmation and an audit entry.
- Automated fixes stay off unless an administrator turns them on.
- Show client details only to roles that need them. Use made-up client data in tests.
- Run port scans and probes only against authorised addresses.
- Meet every requirement in `SECURITY.md`.
- Do not weaken a safety rule to make a test or feature work.

## Testing

- Add tests for important functionality: valid input, bad input and failure.
- Use pytest for the backend and Vitest for the UI *(proposed)*.
- Test against simulated SNMP devices. Unit tests make no real network calls.
- Never test a device change on the production network. Use a lab device.
- Test each OLT driver with recorded output, then on real hardware.
- Load test polling with 1,000 devices before a release.
- Run tests after each change and fix failures before continuing.
- Say clearly what was not tested.

## Git

- Work on a branch, not on `main`.
- Make small commits, one purpose each.
- Write descriptive messages, such as `alerts: group ONU LOS events`.
- Do not commit secrets, build output, device configs or client data.

## Definition of Done

- The feature matches `PRD.md`.
- Tests pass, including the related checks in `TEST_PLAN.md`.
- Permissions and audit entries are in place where needed.
- Documents are updated if behaviour or design changed.
- `TASKS.md` and `MEMORY.md` reflect the new state.
