/** Small vector cameos. The face, headdress and insignia stay legible at node size. */
export function Olympian({ name }: { name: string }) {
  const wing = name === "Hermes";
  const helmet = name === "Athena";
  const forge = name.startsWith("Hephaestus");
  const eye = name === "Argus";
  const beard = ["Zeus", "Chronos", "Prometheus"].includes(name) || forge;
  const gold = "var(--accent)";
  const ink = "var(--text-ink)";
  const paper = "var(--surface-paper)";
  return <svg className="olympian" viewBox="0 0 64 64" fill="none" aria-hidden="true"
    strokeLinecap="round" strokeLinejoin="round">
    <circle cx="32" cy="32" r="30" fill="var(--surface-raised)" stroke="currentColor" />
    <circle cx="32" cy="32" r="27" fill="currentColor" opacity=".12" />
    <path d="M14 51Q17 45 27 43H37Q47 45 50 51Q33 67 14 51" fill="currentColor" />
    <path d="m20 49 14 9m8-10-11 7" stroke={paper} strokeWidth="1.5"/>
    <g className="olympian-head">
      <path d="M17 30Q12 21 22 18Q23 11 32 14Q42 10 44 20Q52 21 47 34L49 44Q32 51 15 44Z" fill={ink}/>
      <path d="M20 29Q22 32 30 23Q34 28 44 28L43 37Q41 45 32 48Q23 45 21 37Z"
        fill={paper} stroke={ink} strokeWidth="1.6"/>
      <path d="m24 31 5 1m6 0 5-1m-8 2-1 4h2m-4 3q3 2 6 0" stroke={ink} strokeWidth="1.35"/>
      <path className="olympian-eyes" d="M27 33v1m10-1v1" stroke={ink} strokeWidth="2.4"/>
      {beard && <g fill={ink}>
        <path d="M20 34Q24 40 29 38L32 39L35 38Q41 40 44 34Q45 47 32 53Q20 48 20 34"/>
        <path d="M29 41h6m-8 2 2 3m6 0 2-3" stroke={paper} strokeWidth="1.2"/>
      </g>}
      {helmet && <>
        <path d="M18 22Q12 7 32 6Q47 6 49 18L40 16Q32 10 26 19Z" fill="var(--bad)"/>
        <path d="M17 39V24Q19 13 32 12Q46 14 47 24V39L42 32V26L32 29L22 26V32Z" fill={gold} stroke={ink}/>
        <path d="M32 14V36M19 22L32 25L45 22" stroke={paper} strokeWidth="2"/>
      </>}
      {wing && <>
        <path d="M16 23Q32 1 48 23L51 26H13Z" fill={gold}/>
        <path d="M22 23Q22 17 8 13Q11 25 22 23M42 23Q42 17 56 13Q53 25 42 23" fill={paper} stroke={ink}/>
      </>}
      {name === "Zeus" && <>
        <path d="M17 24L15 15L26 20L32 10L38 20L49 15L47 24Z" fill={gold}/>
        <path d="M34 13L28 21H32L30 27L36 19H32Z" fill={paper}/>
        <path d="M47 36L40 47H46L42 55L55 42H49L53 36Z" fill={gold} stroke={paper}/>
      </>}
      {forge && <>
        <path d="M15 26H49L46 18H18Z" fill={gold} stroke={ink}/>
        {[25,39].map(x => <circle key={x} cx={x} cy="23" r="5" fill={ink} stroke={paper} strokeWidth="1.5"/>)}
        <path d="m22 23 3-2m11 2 3-2" stroke={paper}/>
      </>}
      {eye && <>
        <path d="M13 25Q31 5 51 25Q31 35 13 25" fill="currentColor"/>
        <path d="M22 23Q32 12 42 23Q32 31 22 23" fill={paper}/>
        <circle cx="32" cy="22" r="3.6" fill={ink}/>
      </>}
      {name === "Prometheus" && <path d="M25 24Q17 18 29 12L34 4Q43 14 37 24L32 17L30 24Z" fill={gold}/>}
      {name === "Chronos" && <g stroke={gold} strokeWidth="2">
        <circle cx="32" cy="19" r="7" fill={paper}/><path d="M32 14V19L36 21"/>
      </g>}
      {name === "Momus" && <path d="M20 29L32 33L44 29L39 37L32 35L25 37Z" fill={gold}/>}
    </g>
  </svg>;
}
