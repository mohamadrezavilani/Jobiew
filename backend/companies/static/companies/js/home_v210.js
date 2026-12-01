/* v2.1 supplied-homepage preview: live geojson, zero synthetic map pins or scores. */
(() => {
  'use strict';
  const body = document.body;
  const drawer = document.getElementById('drawer');
  const open = document.getElementById('open');
  const close = document.getElementById('close');
  const scrim = document.getElementById('scrim');
  if (drawer && open && close && scrim) {
    let priorFocus = null;
    let inertItems = [];
    const hide = () => {
      drawer.inert = true;
      drawer.classList.remove('show');
      scrim.hidden = true;
      scrim.classList.remove('show');
      open.setAttribute('aria-expanded', 'false');
      document.body.style.overflow = '';
      inertItems.forEach(el => el.inert = false);
      inertItems = [];
      if (priorFocus && priorFocus.isConnected) priorFocus.focus();
    };
    open.addEventListener('click', () => {
      priorFocus = document.activeElement;
      inertItems = [...document.body.children].filter(el => el !== drawer && el !== scrim && !el.inert);
      inertItems.forEach(el => el.inert = true);
      scrim.hidden = false;
      scrim.classList.add('show');
      drawer.inert = false;
      drawer.classList.add('show');
      open.setAttribute('aria-expanded', 'true');
      document.body.style.overflow = 'hidden';
      close.focus();
    });
    close.addEventListener('click', hide);
    scrim.addEventListener('click', hide);
    document.addEventListener('keydown', event => {
      if (drawer.inert) return;
      if (event.key === 'Escape') { event.preventDefault(); hide(); return; }
      if (event.key !== 'Tab') return;
      const focusable = [...drawer.querySelectorAll(
        'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled])'
      )].filter(el => el.getClientRects().length);
      if (!focusable.length) { event.preventDefault(); close.focus(); return; }
      const first = focusable[0], last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault(); last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault(); first.focus();
      }
    });
    document.addEventListener('focusin', event => {
      if (!drawer.inert && !drawer.contains(event.target)) close.focus();
    });
  }

  // Server-authoritative sorting, with the original submit button as no-JS fallback.
  const sort = document.getElementById('sort');
  if (sort && sort.form) {
    sort.form.classList.add('sort-live-v251');
    sort.addEventListener('change', () => sort.form.requestSubmit());
  }
  const mapEl = document.getElementById('home-map');
  const fallback = document.getElementById('map-fallback');
  const mapcount = document.getElementById('mapcount');
  const heading = document.getElementById('map-fallback-title');
  const description = document.getElementById('map-fallback-text');
  if (!mapEl || !fallback || !heading || !description) return;
  const rows = new Map([...document.querySelectorAll('.company[data-company-id]')]
    .map(row => [row.dataset.companyId, row]));
  const status = (title, explanation) => {
    heading.textContent = title;
    description.textContent = explanation;
    fallback.hidden = false;
    mapEl.hidden = true;
    if (mapcount) mapcount.hidden = true;
    rows.forEach(row => { const button = row.querySelector('.company-map-select'); if (button) button.hidden = true; });
  };
  const isValid = feature => {
    const coords = feature?.geometry?.coordinates;
    const properties = feature?.properties;
    return Array.isArray(coords) && coords.length === 2
      && coords.every(Number.isFinite) && Math.abs(coords[0]) <= 180
      && Math.abs(coords[1]) <= 90 && typeof properties?.company_id === 'string'
      && rows.has(properties.company_id);
  };
  const loadAsset = (tag, url) => new Promise((resolve, reject) => {
    const el = document.createElement(tag);
    if (tag === 'script') { el.src = url; el.async = true; }
    else { el.rel = 'stylesheet'; el.href = url; }
    el.referrerPolicy = 'no-referrer';
    el.onload = resolve;
    el.onerror = () => reject(new Error('Map asset unavailable'));
    document.head.appendChild(el);
  });
  (async () => {
    if (!rows.size) {
      status('شرکتی با این شرایط پیدا نشد', 'جست‌وجو یا فیلترها را تغییر بده.');
      return;
    }
    let features;
    try {
      const response = await fetch(body.dataset.geojsonUrl, {
        credentials: 'same-origin', cache: 'no-store'
      });
      if (!response.ok) throw new Error('Location request failed');
      const json = await response.json();
      features = (Array.isArray(json.features) ? json.features : []).filter(isValid);
    } catch (_) {
      status('دریافت موقعیت‌ها ناموفق بود', 'فهرست شرکت‌ها همچنان قابل استفاده است.');
      return;
    }
    if (!features.length) {
      status('مکان تأییدشده‌ای برای این شرکت‌ها نداریم', 'نبود پین به معنی نبود دفتر یا شرکت در تهران نیست.');
      return;
    }
    try {
      await Promise.all([
        loadAsset('link', 'https://unpkg.com/maplibre-gl@5.6.0/dist/maplibre-gl.css'),
        loadAsset('script', 'https://unpkg.com/maplibre-gl@5.6.0/dist/maplibre-gl.js')
      ]);
      if (!window.maplibregl || (typeof maplibregl.supported === 'function' && !maplibregl.supported())) {
        throw new Error('Map unsupported');
      }
      if (typeof maplibregl.setRTLTextPlugin === 'function') {
        try {
          await maplibregl.setRTLTextPlugin(
            'https://unpkg.com/@mapbox/mapbox-gl-rtl-text@0.3.0/dist/mapbox-gl-rtl-text.js', false
          );
        } catch (_) { /* Map remains available even if some RTL labels fail. */ }
      }
      mapEl.hidden = false;
      fallback.hidden = true;
      const map = new maplibregl.Map({
        container: 'home-map', style: 'https://tiles.openfreemap.org/styles/liberty',
        center: [51.3890, 35.6892], zoom: 10,
        attributionControl: true, cooperativeGestures: true
      });
      map.addControl(new maplibregl.NavigationControl({showCompass:false}), 'top-left');
      const bounds = new maplibregl.LngLatBounds();
      const markers = new Map();
      function select(id, fromMap) {
        rows.forEach((row, key) => {
          row.classList.toggle('selected', key === id);
          const button = row.querySelector('.company-map-select');
          if (button) button.setAttribute('aria-pressed', String(key === id));
        });
        markers.forEach((marker, key) => {
          const pin = marker.getElement();
          pin.classList.toggle('jobiew-selected-marker', key === id);
          pin.setAttribute('aria-pressed', String(key === id));
        });
        const item = markers.get(id);
        const card = rows.get(id);
        if (fromMap) {
          card.scrollIntoView({block:'nearest', inline:'nearest'});
        } else if (item) {
          map.setCenter(item.getLngLat());
          if (!item.getPopup().isOpen()) item.togglePopup();
        }
      }
      for (const feature of features) {
        const coords = feature.geometry.coordinates;
        const name = String(feature.properties.name || 'شرکت');
        const id = feature.properties.company_id;
        const card = rows.get(id);
        if (markers.has(id)) continue;
        const link = document.createElement('a');
        link.href = card.querySelector('a[href]').href;
        link.textContent = name;
        const content = document.createElement('div');
        content.dir = 'rtl';
        content.appendChild(link);
        const popup = new maplibregl.Popup({offset: 20}).setDOMContent(content);
        const marker = new maplibregl.Marker({color:body.dataset.evaluation === 'interview' ? '#21A6A0' : '#2876B9'})
          .setLngLat(coords).setPopup(popup).addTo(map);
        markers.set(id, marker);
        const pin = marker.getElement();
        pin.setAttribute('role', 'button');
        pin.setAttribute('tabindex', '0');
        pin.setAttribute('aria-label', name);
        pin.setAttribute('aria-pressed', 'false');
        pin.addEventListener('click', () => select(id, true));
        pin.addEventListener('keydown', event => {
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            if (!popup.isOpen()) marker.togglePopup();
            select(id, true);
          }
        });
        const action = card.querySelector('.company-map-select');
        if (action) {
          action.hidden = false;
          action.addEventListener('click', () => select(id, false));
        }
        bounds.extend(coords);
      }
      if (mapcount) {
        mapcount.textContent = markers.size.toLocaleString('fa-IR') + ' مکان تأییدشده در این صفحه';
        mapcount.hidden = false;
      }
      if (markers.size > 1) map.fitBounds(bounds, {padding: 55, maxZoom: 13});
      else map.setCenter(features[0].geometry.coordinates);
      let loaded = false;
      map.on('load', () => { loaded = true; });
      map.on('error', () => {
        // Tile errors after initial successful load must not erase the entire
        // working map or the selected result.
        if (!loaded) status('در نمایش نقشه اختلال پیش آمده است', 'فهرست شرکت‌ها بدون نقشه در دسترس است.');
      });
    } catch (_) {
      status('نقشه در این مرورگر در دسترس نیست', 'فهرست شرکت‌ها و لینک مکان‌های تأییدشده همچنان قابل استفاده‌اند.');
    }
  })();
})();
