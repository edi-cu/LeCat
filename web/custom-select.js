/* LeCat custom dropdown for <select> elements.
   Native select popups are drawn by Windows and always show the system cursor;
   this enhancement keeps the real <select> in sync while rendering the options
   list inside the page so the app's animated cursor and theme apply to it. */
(function () {
  'use strict';

  const FINE_POINTER = !!(window.matchMedia && window.matchMedia('(any-pointer: fine)').matches);
  if (!FINE_POINTER) return;

  let menu = null;
  let currentSelect = null;
  let activeIndex = -1;

  function ensureMenu() {
    if (menu) return menu;
    if (!document.body) return null;
    menu = document.createElement('div');
    menu.className = 'lc-select-menu';
    menu.setAttribute('role', 'listbox');
    menu.hidden = true;
    menu.addEventListener('click', (e) => {
      const btn = e.target instanceof Element ? e.target.closest('.lc-select-option') : null;
      if (!btn || !currentSelect || btn.disabled) return;
      chooseOption(Number(btn.dataset.index));
    });
    menu.addEventListener('pointerdown', (e) => {
      // Keep clicks inside the list from closing it in the document handler.
      e.stopPropagation();
    });
    document.body.appendChild(menu);
    return menu;
  }

  function optionAllowed(opt) {
    if (!opt || opt.disabled) return false;
    const parent = opt.parentElement;
    if (parent && parent.tagName === 'OPTGROUP' && parent.disabled) return false;
    return true;
  }

  function openMenu(select) {
    if (!select || select.disabled || select.multiple || !select.options.length) return;
    const box = ensureMenu();
    if (!box) return;
    closeMenu();
    currentSelect = select;
    box.innerHTML = '';
    const selectedIndex = select.selectedIndex;
    Array.prototype.forEach.call(select.options, (opt, index) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'lc-select-option';
      btn.dataset.index = String(index);
      btn.setAttribute('role', 'option');
      btn.setAttribute('aria-selected', index === selectedIndex ? 'true' : 'false');
      if (index === selectedIndex) btn.classList.add('selected');
      if (!optionAllowed(opt)) {
        btn.disabled = true;
        btn.classList.add('disabled');
      }
      const label = document.createElement('span');
      label.className = 'lc-select-option-label';
      const text = String(opt.label || opt.textContent || '').trim();
      label.textContent = text || '—';
      btn.appendChild(label);
      if (index === selectedIndex) {
        const check = document.createElement('span');
        check.className = 'lc-select-check';
        check.setAttribute('aria-hidden', 'true');
        check.textContent = '✓';
        btn.appendChild(check);
      }
      btn.title = text;
      box.appendChild(btn);
    });
    box.hidden = false;
    positionMenu();
    const selectedBtn = box.querySelector('.lc-select-option.selected');
    if (selectedBtn) selectedBtn.scrollIntoView({ block: 'nearest' });
    try { select.focus({ preventScroll: true }); } catch (e) { /* ignore */ }
    setActiveOption(optionButtons().findIndex((b) => b.classList.contains('selected')), false);
  }

  function positionMenu() {
    if (!menu || !currentSelect) return;
    const rect = currentSelect.getBoundingClientRect();
    const gap = 6;
    const margin = 8;
    const vw = window.innerWidth || 900;
    const vh = window.innerHeight || 650;
    const rtl = getComputedStyle(currentSelect).direction === 'rtl';
    // Size the list to the field width BEFORE measuring it, so its edges line up
    // with the select box (no horizontal jump on first open / different content).
    const width = Math.min(Math.max(160, Math.round(rect.width)), Math.max(160, vw - margin * 2));
    menu.style.width = width + 'px';
    menu.style.minWidth = '0';
    menu.style.maxWidth = 'none';
    const mh = menu.offsetHeight || 0;
    let left = rtl ? rect.right - width : rect.left;
    left = Math.max(margin, Math.min(left, vw - width - margin));
    let top = rect.bottom + gap;
    if (mh && top + mh > vh - margin) {
      const above = rect.top - mh - gap;
      top = above >= margin ? above : Math.max(margin, vh - mh - margin);
    }
    menu.style.left = Math.round(left) + 'px';
    menu.style.top = Math.round(top) + 'px';
  }

  function closeMenu() {
    if (menu) menu.hidden = true;
    currentSelect = null;
    activeIndex = -1;
  }

  function optionButtons() {
    if (!menu) return [];
    return Array.prototype.slice.call(menu.querySelectorAll('.lc-select-option:not(:disabled)'));
  }

  function setActiveOption(index, scroll) {
    if (!menu) return;
    const buttons = optionButtons();
    if (!buttons.length) { activeIndex = -1; return; }
    let btn = null;
    if (index >= 0 && index < buttons.length) btn = buttons[index];
    else {
      const selected = buttons.findIndex((b) => b.classList.contains('selected'));
      btn = buttons[selected >= 0 ? selected : 0];
    }
    activeIndex = buttons.indexOf(btn);
    buttons.forEach((b) => b.classList.remove('active'));
    btn.classList.add('active');
    if (scroll) btn.scrollIntoView({ block: 'nearest' });
  }

  function moveActive(delta) {
    const buttons = optionButtons();
    if (!buttons.length) return;
    const current = activeIndex < 0 ? buttons.findIndex((b) => b.classList.contains('selected')) : activeIndex;
    const next = current < 0
      ? (delta > 0 ? 0 : buttons.length - 1)
      : (current + delta + buttons.length) % buttons.length;
    activeIndex = next;
    buttons.forEach((b) => b.classList.remove('active'));
    buttons[next].classList.add('active');
    buttons[next].scrollIntoView({ block: 'nearest' });
  }

  function chooseOption(index) {
    const select = currentSelect;
    if (!select) return;
    const opt = select.options[index];
    closeMenu();
    if (!opt || !optionAllowed(opt)) return;
    if (select.selectedIndex !== index) {
      select.selectedIndex = index;
      select.dispatchEvent(new Event('input', { bubbles: true }));
      select.dispatchEvent(new Event('change', { bubbles: true }));
    }
    try { select.focus({ preventScroll: true }); } catch (e) { /* ignore */ }
  }

  function selectFromEvent(e) {
    if (!(e.target instanceof Element)) return null;
    return e.target.closest('select');
  }

  function onClick(e) {
    const select = selectFromEvent(e);
    if (select) e.preventDefault();
  }

  function onPointerDown(e) {
    if (!menu || menu.hidden) return;
    if (e.target instanceof Element && menu.contains(e.target)) return;
    if (selectFromEvent(e)) return;
    closeMenu();
  }

  function onMouseDown(e) {
    if (e.button !== 0) return;
    const select = selectFromEvent(e);
    if (!select || select.disabled || select.multiple || !select.options.length) return;
    e.preventDefault();
    if (currentSelect === select && menu && !menu.hidden) {
      closeMenu();
      return;
    }
    openMenu(select);
  }

  function onKeyDown(e) {
    if (menu && !menu.hidden && currentSelect) {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeMenu(); return; }
      if (e.key === 'Tab') { closeMenu(); return; }
      if (e.key === 'ArrowDown') { e.preventDefault(); e.stopPropagation(); moveActive(1); return; }
      if (e.key === 'ArrowUp') { e.preventDefault(); e.stopPropagation(); moveActive(-1); return; }
      if (e.key === 'Home') { e.preventDefault(); setActiveOption(0, true); return; }
      if (e.key === 'End') { e.preventDefault(); const b = optionButtons(); setActiveOption(b.length - 1, true); return; }
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        e.stopPropagation();
        const buttons = optionButtons();
        const btn = buttons[activeIndex];
        if (btn) chooseOption(Number(btn.dataset.index));
        return;
      }
      return;
    }
    const select = selectFromEvent(e);
    if (!select || select.disabled || select.multiple || !select.options.length) return;
    if (e.key === 'Enter' || e.key === ' ' || e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      e.stopPropagation();
      openMenu(select);
      if (e.key === 'ArrowDown') moveActive(1);
      else if (e.key === 'ArrowUp') moveActive(-1);
    }
  }

  function onViewportChange(e) {
    if (!menu || menu.hidden) return;
    if (e && e.type === 'scroll' && e.target instanceof Node && menu.contains(e.target)) return;
    closeMenu();
  }

  document.addEventListener('click', onClick, true);
  document.addEventListener('pointerdown', onPointerDown, true);
  document.addEventListener('mousedown', onMouseDown, true);
  document.addEventListener('keydown', onKeyDown, true);
  window.addEventListener('resize', onViewportChange, { passive: true });
  document.addEventListener('scroll', onViewportChange, true);
})();
