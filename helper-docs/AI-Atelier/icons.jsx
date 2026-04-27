/* global React */
// SF Symbols-style line glyphs. Stroke-based, 1.6px nominal weight.
// Pass size + color via props; defaults to currentColor.

const Icon = ({ name, size = 20, color = "currentColor", strokeWidth = 1.6, style }) => {
  const common = {
    width: size, height: size, viewBox: "0 0 24 24",
    fill: "none", stroke: color, strokeWidth, strokeLinecap: "round", strokeLinejoin: "round",
    style,
  };
  const paths = ICONS[name];
  if (!paths) return <svg {...common}><circle cx="12" cy="12" r="8" /></svg>;
  return <svg {...common}>{paths}</svg>;
};

const ICONS = {
  // nav
  sparkles: <><path d="M12 3v4M12 17v4M3 12h4M17 12h4M5.6 5.6l2.8 2.8M15.6 15.6l2.8 2.8M5.6 18.4l2.8-2.8M15.6 8.4l2.8-2.8"/></>,
  home: <><path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-7h-6v7H4a1 1 0 0 1-1-1z"/></>,
  store: <><path d="M3 9l1.5-4.5a1 1 0 0 1 1-.7h13a1 1 0 0 1 1 .7L21 9M3 9v10a1 1 0 0 0 1 1h16a1 1 0 0 0 1-1V9M3 9h18M8 13h8"/></>,
  grid: <><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></>,
  collection: <><path d="M5 7h14M3 11h18M5 15h14M7 19h10"/></>,
  installed: <><path d="M5 13l4 4L19 7"/><circle cx="12" cy="12" r="9.5"/></>,
  search: <><circle cx="11" cy="11" r="7"/><path d="M16.5 16.5L21 21"/></>,
  filter: <><path d="M4 6h16M7 12h10M10 18h4"/></>,
  bell: <><path d="M6 8a6 6 0 1 1 12 0c0 5 2 6 2 6H4s2-1 2-6zM10 20a2 2 0 0 0 4 0"/></>,
  user: <><circle cx="12" cy="8" r="4"/><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6"/></>,
  settings: <><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1A1.7 1.7 0 0 0 4.6 9a1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></>,

  // category icons
  code:    <><path d="M9 8l-5 4 5 4M15 8l5 4-5 4M14 4l-4 16"/></>,
  zap:     <><path d="M13 2L4 14h7l-1 8 9-12h-7z"/></>,
  chart:   <><path d="M4 20V10M10 20V4M16 20v-8M22 20H2"/></>,
  brain:   <><path d="M9 4a3 3 0 0 0-3 3v.5A3 3 0 0 0 4 10.5v3A3 3 0 0 0 6 16.5V17a3 3 0 0 0 3 3M15 4a3 3 0 0 1 3 3v.5a3 3 0 0 1 2 3v3a3 3 0 0 1-2 3V17a3 3 0 0 1-3 3M9 4v16M15 4v16"/></>,
  beaker:  <><path d="M9 3v6l-5 9a2 2 0 0 0 1.7 3h12.6a2 2 0 0 0 1.7-3L15 9V3M8 3h8M7 14h10"/></>,
  briefcase: <><rect x="3" y="7" width="18" height="13" rx="2"/><path d="M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2M3 13h18"/></>,
  paintbrush: <><path d="M19 3l2 2-9 9-3-3 9-9zM9 14l-3 3 1 4 4-1 3-3M5 21l-2-2"/></>,
  cart:    <><circle cx="9" cy="20" r="1.5"/><circle cx="17" cy="20" r="1.5"/><path d="M3 4h2l3 12h11l2-8H6"/></>,
  message: <><path d="M21 11.5a8.4 8.4 0 0 1-9 8.4l-5 1 1-4.5A8.5 8.5 0 1 1 21 11.5z"/></>,
  shield:  <><path d="M12 3l8 3v6c0 5-3.5 8.5-8 9-4.5-.5-8-4-8-9V6z"/></>,
  database: <><ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/></>,
  globe:   <><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18 14 14 0 0 1 0-18z"/></>,
  cloud:   <><path d="M7 18a4 4 0 0 1-1-7.9A6 6 0 0 1 18 9a4 4 0 0 1 0 9z"/></>,
  // controls
  plus: <><path d="M12 5v14M5 12h14"/></>,
  check: <><path d="M5 13l4 4L19 7"/></>,
  chevronRight: <><path d="M9 6l6 6-6 6"/></>,
  chevronLeft: <><path d="M15 6l-6 6 6 6"/></>,
  chevronDown: <><path d="M6 9l6 6 6-6"/></>,
  close: <><path d="M6 6l12 12M18 6L6 18"/></>,
  arrowUp: <><path d="M12 19V5M5 12l7-7 7 7"/></>,
  arrowRight: <><path d="M5 12h14M12 5l7 7-7 7"/></>,
  arrowUpRight: <><path d="M7 17L17 7M9 7h8v8"/></>,
  star: <><path d="M12 3l2.6 6 6.4.6-4.9 4.4 1.5 6.4L12 17.3l-5.6 3.1 1.5-6.4L3 9.6 9.4 9z"/></>,
  starFill: <><path fill="currentColor" stroke="none" d="M12 3l2.6 6 6.4.6-4.9 4.4 1.5 6.4L12 17.3l-5.6 3.1 1.5-6.4L3 9.6 9.4 9z"/></>,
  download: <><path d="M12 4v12M6 10l6 6 6-6M4 20h16"/></>,
  bookmark: <><path d="M6 3h12v18l-6-4-6 4z"/></>,
  play: <><path d="M6 4l14 8-14 8z" fill="currentColor" stroke="none"/></>,
  pause: <><rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/></>,
  bolt: <><path d="M13 2L4 14h7l-1 8 9-12h-7z"/></>,
  link: <><path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7L11 7M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7L13 17"/></>,
  more: <><circle cx="5" cy="12" r="1.4"/><circle cx="12" cy="12" r="1.4"/><circle cx="19" cy="12" r="1.4"/></>,
  trash: <><path d="M4 7h16M9 7V4h6v3M6 7l1 13a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-13"/></>,
  share: <><circle cx="6" cy="12" r="2"/><circle cx="18" cy="6" r="2"/><circle cx="18" cy="18" r="2"/><path d="M8 11l8-4M8 13l8 4"/></>,
  document: <><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9zM14 3v6h6M8 13h8M8 17h6"/></>,
  flame: <><path d="M12 22a7 7 0 0 0 7-7c0-3-2-5-3-7-1 1-2 1-3 0-1-2-1-4 0-6-3 1-8 5-8 11a7 7 0 0 0 7 9z"/></>,
  sun: <><circle cx="12" cy="12" r="4"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1"/></>,
  moon: <><path d="M21 13A9 9 0 1 1 11 3a7 7 0 0 0 10 10z"/></>,
  lock: <><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></>,
  lightning: <><path d="M13 2L4 14h7l-1 8 9-12h-7z"/></>,
  github: <><path d="M9 19c-4 1.5-4-2-6-2m12 5v-3.5a3 3 0 0 0-1-2.3c3.4-.4 7-1.7 7-7.6a6 6 0 0 0-1.7-4.1 5.6 5.6 0 0 0-.1-4.1s-1.4-.4-4.5 1.7a15.3 15.3 0 0 0-8 0C3.6 1 2.2 1.4 2.2 1.4a5.6 5.6 0 0 0-.1 4.1A6 6 0 0 0 .4 9.6c0 5.8 3.6 7.2 7 7.6a3 3 0 0 0-1 2.3V23"/></>,
};

window.Icon = Icon;
