/*
 * Shared fetch() wrapper:
 * 1. Attaches X-CSRFToken from <meta name="csrf-token"> on same-origin mutating requests.
 * 2. Redirects cleanly to /auth/login when a 401 with login_required arrives.
 */
(function () {
    if (!window.fetch || window.__iTestAuthFetch) return;
    window.__iTestAuthFetch = true;
    const nativeFetch = window.fetch.bind(window);
    let redirecting = false;

    function getCsrfToken() {
        const meta = document.querySelector('meta[name="csrf-token"]');
        return meta ? meta.getAttribute('content') : '';
    }

    window.fetch = function (input, init) {
        const options = Object.assign({}, init || {});
        const url = typeof input === 'string' ? input : (input && input.url) || '';
        const sameOrigin = !/^https?:\/\//i.test(url) || url.startsWith(location.origin);
        const method = (options.method || (input && input.method) || 'GET').toUpperCase();

        if (sameOrigin && ['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
            const csrf = getCsrfToken();
            if (csrf) {
                const headers = new Headers(options.headers || (input instanceof Request ? input.headers : undefined));
                if (!headers.has('X-CSRFToken')) {
                    headers.set('X-CSRFToken', csrf);
                }
                options.headers = headers;
            }
        }

        return nativeFetch(input, options).then(res => {
            if (res.status === 401 && sameOrigin && !redirecting) {
                res.clone().json().then(data => {
                    if (data && data.login_required && !redirecting) {
                        redirecting = true;
                        if (typeof showToast === 'function') showToast('Your session has expired. Redirecting to login...', 'info');
                        setTimeout(() => { location.href = '/auth/login'; }, 900);
                    }
                }).catch(() => {});
            }
            return res;
        });
    };
})();
