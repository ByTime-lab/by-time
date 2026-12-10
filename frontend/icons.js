(() => {
  const paths = {
    home:'<rect x="3" y="3" width="7" height="7" rx="1.6"/><rect x="14" y="3" width="7" height="7" rx="1.6"/><rect x="3" y="14" width="7" height="7" rx="1.6"/><rect x="14" y="14" width="7" height="7" rx="1.6"/>',
    nutrition:'<path d="M5 3v5a3 3 0 0 0 6 0V3M8 3v18M18.8 3c-3 2.3-4.2 6.2-4.2 10h4.2m0-10v18"/>',
    training:'<path d="m3.8 9.2 3.6-3.6 3 3m3.2 6.8 3 3 3.6-3.6M6.2 7l10.9 10.9M7 6.2l10.9 10.9M2.7 8.8l4.7-4.7m9.1 15.8 4.7-4.7M2.3 5.5l2.5-2.6m14.4 18.2 2.5-2.6"/>',
    barbell:'<rect x="3.7" y="6.4" width="3.8" height="11.2" rx="1.2"/><rect x="16.5" y="6.4" width="3.8" height="11.2" rx="1.2"/><path d="M7.5 12h9M1.6 9.5v5m20.8-5v5"/>',
    insights:'<path d="M3 3v17h18M6.5 14.5l4.1-4.3 3.6 2.7 5.4-6.1"/>',
    profile:'<circle cx="12" cy="8" r="3.5"/><path d="M4.8 20c.7-4.2 3.3-6.4 7.2-6.4s6.5 2.2 7.2 6.4"/>',
    sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4m0-14.2-1.4 1.4M6.3 17.7l-1.4 1.4"/>',
    moon:'<path d="M20 14.2A8.7 8.7 0 0 1 9.8 4a8.8 8.8 0 1 0 10.2 10.2Z"/>',
    calendar:'<rect x="3.5" y="5" width="17" height="15.5" rx="2.6"/><path d="M7.5 3v4m9-4v4m-13 3.3h17m-13 4.3h2m3 0h2"/>',
    spark:'<path d="m12 2 2.1 6.3 6.4 2.2-6.4 2.2L12 19l-2.3-6.3-6.2-2.2 6.2-2.2L12 2Z"/><path d="M19 16v5m-2.5-2.5h5"/>',
    flame:'<path d="M12.5 2.5c.7 5.6-3.6 6.4-3.1 10.7-1.6-.6-2.2-2.1-2.3-3.5-2.1 2.2-3.5 4.6-2.5 7.7 1 3.2 4.3 4.6 7.4 4.6 4.7 0 8-3.1 7.7-7.6-.2-3.7-2.8-6.7-4.4-8.2.1 2.1-.3 3.4-1.3 4.4.3-2.8.1-5.4-1.5-8.1Z"/>',
    check:'<path d="m5 12 4.5 4.5L19 7"/>', camera:'<path d="M3 7.8h4.2l1.9-3h5.8l1.9 3H21v11H3Z"/><circle cx="12" cy="13" r="3.1"/>',
    video:'<rect x="2.8" y="6" width="12.8" height="12" rx="2.4"/><path d="m15.6 10 5.6-3v10l-5.6-3"/>',
    chat:'<path d="M20.6 11.4a8.6 8.6 0 0 1-8.9 8.3 10.2 10.2 0 0 1-3.4-.6l-5.2 1.3 1.5-4.3a8.2 8.2 0 0 1-1.4-4.7 8.7 8.7 0 0 1 17.4 0Z"/><path d="M8.5 11.5h.1m3.3 0h.1m3.3 0h.1"/>',
    trend:'<path d="m3 7 6.5 6.5 4-4 7.5 7.5m-6 0h6v-6"/>',
    chart:'<path d="M2.5 15.5l5-5 4 2.7L17 7l4.5 2"/>',
    heart:'<path d="M2 12h4l2.2-5 4.1 10 2.8-7 1.9 2H22"/>',
    chevron:'<path d="m9 5.5 6.5 6.5L9 18.5"/>',
    grip:'<path d="M5 6h14M5 12h14M5 18h14"/>',
    plus:'<path d="M12 5v14M5 12h14"/>',
    medal:'<circle cx="12" cy="9" r="5.5"/><path d="m8.8 13.6-1.5 7 4.7-2.3 4.7 2.3-1.5-7"/>',
    leaf:'<path d="M20 3.5c.5 6-1.7 13.3-8.7 13.3-3.3 0-5.6-2-5.6-5.1C5.7 5 14 5.2 20 3.5ZM3 20l12-10"/>',
    scale:'<rect x="3.2" y="3.2" width="17.6" height="17.6" rx="3.3"/><path d="M7.5 9a6.5 6.5 0 0 1 9 0L12 13Zm4.5 4 1.3-5"/>'
  };
  window.btIcon=(name,size=20)=>'<svg width="'+size+'" height="'+size+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+(paths[name]||'')+'</svg>';
})();
