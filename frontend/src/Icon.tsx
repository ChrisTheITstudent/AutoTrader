const paths = {
  dashboard: 'M3 3h7v9H3z M14 3h7v5h-7z M14 12h7v9h-7z M3 16h7v5H3z',
  lab: 'M9 3h6 M10 3v6L4 19q-1 2 2 2h12q3 0 2-2L14 9V3 M8 14h8',
  system: 'M3 4h18v13H3z M7 21h10 M12 17v4 M6 11h3l2-4 3 7 2-3h2',
  shield: 'M12 2l8 3v6q0 7-8 11-8-4-8-11V5z M8 11l3 3 5-5',
  sliders: 'M3 7h4m4 0h10M7 5h4v4H7z M3 17h10m4 0h4m-8-2h4v4h-4z',
  calendar: 'M4 5h16v16H4z M4 10h16 M8 3v4m8-4v4',
  line: 'M3 18l6-7 4 3 8-9 M15 5h6v6',
  switch: 'M4 7h16l-4-4m4 14H4l4 4',
  pulse: 'M2 12h5l4-9 3 18 3-9h5',
  btc: 'M7 5h7c5 0 5 7 0 7H9m0 0h6c5 0 5 7 0 7H7M9 5v14M11 3v2m3-2v2m-3 14v2m3-2v2',
  eth: 'M12 2l7 10-7 4-7-4z M5 15l7 7 7-7 M12 2v14',
  cash: 'M3 5h18v14H3z M3 9l4-4m10 14 4-4 M12 9a3 3 0 1 0 .01 0',
  learning:'M2 9l10-5 10 5-10 5z M6 11v6l6 3 6-3v-6M22 9v7',
  ledger:'M5 3h14v18l-3-2-4 2-4-2-3 2z M9 8h6M9 12h6M9 16h3',
  compare:'M4 20v-8h3v8z M11 20V4h3v16z M18 20V8h3v12z',
  play:'M7 4l12 8-12 8z', pause:'M8 5v14M16 5v14', end:'M5 5l10 7-10 7z M19 5v14',
  export:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  target:'M12 3a9 9 0 1 0 .01 0 M12 7a5 5 0 1 0 .01 0 M12 11v2',
  up:'M6 15l6-6 6 6',down:'M6 9l6 6 6-6',close:'M6 6l12 12 M18 6 6 18',
  expand:'M4 9V4h5M15 20h5v-5M4 4l6 6M14 14l6 6',
  arrow:'M4 12h16m-6-6 6 6-6 6',check:'M5 12l4 4L19 6',clock:'M12 3a9 9 0 1 0 .01 0 M12 7v5l3 2',
  info:'M12 3a9 9 0 1 0 .01 0 M12 11v5m0-9v.5',
};
export type Glyph = keyof typeof paths;
export function Icon({name, size=18}: {name: Glyph; size?: number}) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <path d={paths[name]}/>
  </svg>;
}
