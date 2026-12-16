/* ==========================================================================
   iTEST OMR Interactive Behaviours (Marquee, Sticky Nav, Sheets, Accordions, Segs, Search, Toasts, Motion)
   ========================================================================== */
(function () {
    const prefersReduced = () => window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    // 1. Toast Notification ("Answer saved" pill toast)
    window.omrToast = function (text, kind) {
        let host = document.getElementById('omrToastHost');
        if (!host) {
            host = document.createElement('div');
            host.id = 'omrToastHost';
            host.className = 'omr-toast-host';
            document.body.appendChild(host);
        }
        const el = document.createElement('div');
        el.className = 'toast omr-toast-anim';
        const sqBg = kind === 'error' ? 'background:var(--coral);color:#fff' : '';
        const iconSvg = kind === 'error'
            ? '<svg class="ico" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="12" x2="12" y1="8" y2="12"/><line x1="12" x2="12.01" y1="16" y2="16"/></svg>'
            : '<svg class="ico" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="m9 12 2 2 4-4"/><path d="M12 2a10 10 0 1 0 10 10A10 10 0 0 0 12 2Z"/></svg>';
        el.innerHTML = `<span class="sq" style="${sqBg}">${iconSvg}</span><span></span>`;
        el.querySelector('span:last-child').textContent = text;
        host.appendChild(el);
        setTimeout(() => {
            el.style.opacity = '0';
            el.style.transition = 'opacity 160ms ease';
            setTimeout(() => el.remove(), 180);
        }, 1800);
    };

    window.showToast = function (msg, type) {
        window.omrToast(msg, type === 'error' ? 'error' : 'ok');
    };

    // 2. Bottom Sheet & Modal Open / Close + Escape Key + Cmd+K
    window.omrOpenSheet = function (id) {
        const wrap = document.getElementById(id);
        if (!wrap) return;
        wrap.classList.remove('hidden');
        wrap.classList.add('is-open');
        const firstBtn = wrap.querySelector('button, a, input, [tabindex]:not([tabindex="-1"])');
        if (firstBtn) setTimeout(() => firstBtn.focus({ preventScroll: true }), 40);
    };

    window.omrCloseSheet = function (id) {
        const wrap = document.getElementById(id);
        if (!wrap) return;
        wrap.classList.add('hidden');
        wrap.classList.remove('is-open');
    };

    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') {
            document.querySelectorAll('[data-omr-sheet]:not(.hidden)').forEach(el => el.classList.add('hidden'));
            document.querySelectorAll('.omr-sheet-wrap.is-open').forEach(el => el.classList.remove('is-open'));
        }
        if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
            const modal = document.getElementById('omrQuickSearchModal');
            if (modal) {
                e.preventDefault();
                modal.classList.toggle('hidden');
                const inp = modal.querySelector('input');
                if (inp && !modal.classList.contains('hidden')) inp.focus();
            }
        }
    });

    document.addEventListener('DOMContentLoaded', () => {
        // 3. Marquee Floating Pause / Play Button
        document.querySelectorAll('[data-marq-toggle]').forEach(btn => {
            const band = btn.closest('.marq-band');
            const track = band ? band.querySelector('.marq-track') : null;
            const icoPause = btn.querySelector('[data-marq-ico-pause]');
            const icoPlay = btn.querySelector('[data-marq-ico-play]');
            if (!track) return;
            btn.addEventListener('click', () => {
                const paused = track.classList.toggle('is-paused');
                btn.setAttribute('aria-pressed', paused ? 'true' : 'false');
                btn.setAttribute('aria-label', paused ? 'Resume scrolling strip' : 'Pause scrolling strip');
                if (icoPause) icoPause.style.display = paused ? 'none' : '';
                if (icoPlay) icoPlay.style.display = paused ? '' : 'none';
            });
        });

        // 4. Sticky Landing Header scroll state
        const stickyNavs = document.querySelectorAll('.landing-nav-sticky, .landing-mob-nav');
        if (stickyNavs.length) {
            const onNavScroll = () => {
                const scrolled = window.scrollY > 18;
                stickyNavs.forEach(el => el.classList.toggle('is-scrolled', scrolled));
            };
            window.addEventListener('scroll', onNavScroll, { passive: true });
            onNavScroll();
        }

        // 5. FAQ Accordion (supports both [data-faq-item] and [data-omr-faq])
        const plusSvg = '<svg class="ico" style="width:16px;height:16px" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14"/><path d="M12 5v14"/></svg>';
        const minusSvg = '<svg class="ico" style="width:16px;height:16px" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14"/></svg>';
        document.querySelectorAll('[data-faq-item], [data-omr-faq]').forEach(card => {
            const toggle = () => {
                const isOpen = card.classList.toggle('open');
                card.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
                const body = card.querySelector('[data-faq-body], .faq-body');
                if (body) {
                    body.style.display = isOpen ? '' : 'none';
                    body.classList.toggle('hidden', !isOpen);
                }
                const pm = card.querySelector('.pm');
                if (pm) pm.innerHTML = isOpen ? minusSvg : plusSvg;
            };
            card.addEventListener('click', toggle);
            card.addEventListener('keydown', (e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    toggle();
                }
            });
        });

        // 6. Interactive Segmented Controls (.seg) for any seg without custom handler
        document.querySelectorAll('.seg').forEach(seg => {
            if (seg.hasAttribute('data-hist-seg')) return;
            seg.querySelectorAll('button').forEach(btn => {
                btn.addEventListener('click', () => {
                    seg.querySelectorAll('button').forEach(b => b.classList.remove('on'));
                    btn.classList.add('on');
                });
            });
        });

        // 7. Landing Sticky Mobile CTA (L-m-landing-fold)
        const stickyCta = document.getElementById('landingMobileStickyCta');
        if (stickyCta && stickyCta.dataset.force !== '1') {
            const onScroll = () => {
                const show = window.scrollY > 360 && (window.innerHeight + window.scrollY) < (document.body.offsetHeight - 420);
                stickyCta.classList.toggle('is-visible', show);
            };
            window.addEventListener('scroll', onScroll, { passive: true });
            onScroll();
        }

        // 8. Touch drag-to-dismiss on bottom sheets
        document.querySelectorAll('[data-omr-sheet], .omr-sheet-wrap').forEach(wrap => {
            const sheet = wrap.querySelector('.sheet');
            const scrim = wrap.querySelector('.scrim');
            if (scrim && !scrim.getAttribute('onclick')) {
                scrim.addEventListener('click', () => {
                    wrap.classList.add('hidden');
                    wrap.classList.remove('is-open');
                });
            }
            if (!sheet) return;
            let startY = 0, startT = 0, dy = 0, dragging = false;
            sheet.addEventListener('touchstart', (e) => {
                if (sheet.scrollTop > 4) return;
                startY = e.touches[0].clientY;
                startT = performance.now();
                dy = 0;
                dragging = true;
            }, { passive: true });
            sheet.addEventListener('touchmove', (e) => {
                if (!dragging) return;
                dy = Math.max(0, e.touches[0].clientY - startY);
                if (dy > 0) sheet.style.transform = `translate(-50%, ${dy}px)`;
            }, { passive: true });
            sheet.addEventListener('touchend', () => {
                if (!dragging) return;
                dragging = false;
                const dt = Math.max(1, (performance.now() - startT) / 1000);
                const vel = dy / dt;
                sheet.style.transform = '';
                if (dy > sheet.offsetHeight * 0.3 || vel > 800) {
                    wrap.classList.add('hidden');
                    wrap.classList.remove('is-open');
                }
            });
        });

        // 9. Result Count-up (preserves % suffix span)
        if (!prefersReduced() && !document.documentElement.dataset.qaMode) {
            document.querySelectorAll('[data-countup]').forEach(el => {
                const target = parseFloat(el.dataset.countup);
                if (isNaN(target)) return;
                const firstNode = el.firstChild;
                const dur = 800;
                const t0 = performance.now();
                const step = (now) => {
                    const p = Math.min(1, (now - t0) / dur);
                    const eased = 1 - Math.pow(1 - p, 3);
                    const val = Math.round(target * eased);
                    if (firstNode && firstNode.nodeType === Node.TEXT_NODE) {
                        firstNode.textContent = String(val);
                    }
                    if (p < 1) requestAnimationFrame(step);
                };
                requestAnimationFrame(step);
            });
        }

        // 10. PWA Service Worker Registration + Web Push Manager (iOS 16.4+ PWA & Android)
        if ('serviceWorker' in navigator && !document.documentElement.dataset.qaMode) {
            navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(() => {});
        }
    });

    function urlBase64ToUint8Array(base64String) {
        const padding = '='.repeat((4 - (base64String.length % 4)) % 4);
        const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
        const rawData = window.atob(base64);
        const outputArray = new Uint8Array(rawData.length);
        for (let i = 0; i < rawData.length; ++i) outputArray[i] = rawData.charCodeAt(i);
        return outputArray;
    }

    window.itestPush = {
        isSupported() {
            return ('serviceWorker' in navigator) && ('Notification' in window);
        },
        isStandalone() {
            return (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) || window.navigator.standalone === true;
        },
        async getConfig() {
            const res = await fetch('/api/push/config', { headers: { 'Accept': 'application/json' } });
            if (!res.ok) return { push_enabled: false, vapid_public_key: '', subscribed_count: 0 };
            return res.json();
        },
        async enable() {
            if (!this.isSupported()) {
                return { ok: false, reason: 'unsupported' };
            }
            const perm = await Notification.requestPermission();
            if (perm !== 'granted') {
                return { ok: false, reason: 'denied' };
            }
            const cfg = await this.getConfig();
            let subJson = {};
            try {
                const reg = await navigator.serviceWorker.ready;
                if (reg.pushManager && cfg.vapid_public_key) {
                    let sub = await reg.pushManager.getSubscription();
                    if (!sub) {
                        sub = await reg.pushManager.subscribe({
                            userVisibleOnly: true,
                            applicationServerKey: urlBase64ToUint8Array(cfg.vapid_public_key)
                        });
                    }
                    subJson = sub.toJSON();
                }
            } catch (_) {}
            const csrf = document.querySelector('meta[name="csrf-token"]')?.content || '';
            const res = await fetch('/api/push/subscribe', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
                body: JSON.stringify({ subscription: subJson })
            });
            return { ok: res.ok, permission: perm, hasVapid: Boolean(cfg.vapid_public_key) };
        },
        async disable() {
            let endpoint = '';
            try {
                const reg = await navigator.serviceWorker.ready;
                if (reg.pushManager) {
                    const sub = await reg.pushManager.getSubscription();
                    if (sub) {
                        endpoint = sub.endpoint;
                        await sub.unsubscribe();
                    }
                }
            } catch (_) {}
            const csrf = document.querySelector('meta[name="csrf-token"]')?.content || '';
            const res = await fetch('/api/push/unsubscribe', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
                body: JSON.stringify({ endpoint, disable_all: true })
            });
            return { ok: res.ok };
        },
        async sendTest() {
            const csrf = document.querySelector('meta[name="csrf-token"]')?.content || '';
            const res = await fetch('/api/push/test', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf }
            });
            if (this.isSupported() && Notification.permission === 'granted') {
                try {
                    const reg = await navigator.serviceWorker.ready;
                    await reg.showNotification('iTEST · Notifications active', {
                        body: 'Mock exam reminders and result alerts are turned on for this device.',
                        icon: '/static/brand/itest-pwa-192.png',
                        badge: '/static/brand/itest-2-tick-favicon-32.png',
                        data: { url: '/notifications' }
                    });
                } catch (_) {}
            }
            return res.ok;
        }
    };
})();
