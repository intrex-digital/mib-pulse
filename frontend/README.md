# Frontend

The frontend is a React application built with Vite, strict TypeScript, and
Tailwind CSS v4. Use Node.js `^20.19.0` or `>=22.12.0`.

The design palette is available as Tailwind color utilities. Apply
`data-theme="light"` or `data-theme="dark"` to an ancestor to activate its
palette. The app shell follows the system theme until the user chooses one;
explicit theme choices are saved in local storage. The sidebar, global search,
alert count and account menu are shell controls; feature data will be connected
as the later tasks build those screens and APIs.

From the repository root:

```powershell
cd frontend
npm ci
npm run dev
```

Run the frontend checks from `frontend/`:

```powershell
npm run lint
npm test
npm run build
```

`npm run build` type-checks the application and creates a production build.
Vitest uses jsdom and React Testing Library for component tests; Biome checks
linting and formatting.
