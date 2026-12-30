/* Lavamaster — helpers de interfaz */

function showToast(message, type = 'success') {
    let container = document.querySelector('.toast-container');
    if (!container) {
        container = document.createElement('div');
        container.className = 'toast-container';
        document.body.appendChild(container);
    }
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.textContent = message;
    container.appendChild(toast);
    setTimeout(() => toast.remove(), 3500);
}

function positionTouchOverlays() {
    if (!document.body.classList.contains('touch-mode')) return;
    const vv = window.visualViewport;
    const height = vv ? vv.height : window.innerHeight;
    const top = vv ? vv.offsetTop : 0;
    document.querySelectorAll('.modal-overlay:not(.hidden)').forEach(overlay => {
        overlay.style.top = top + 'px';
        overlay.style.height = height + 'px';
    });
}

window.addEventListener('resize', positionTouchOverlays);
if (window.visualViewport) {
    window.visualViewport.addEventListener('resize', positionTouchOverlays);
    window.visualViewport.addEventListener('scroll', positionTouchOverlays);
}

function openModal(id) {
    const el = document.querySelector(id);
    if (!el) return;
    el.classList.remove('hidden');
    el.setAttribute('aria-hidden', 'false');
    positionTouchOverlays();
    const firstInput = el.querySelector('input[name="name"], input[type="text"]');
    if (firstInput && !firstInput.readOnly) firstInput.focus();
}

function closeModal(el) {
    el.classList.add('hidden');
    el.setAttribute('aria-hidden', 'true');
    el.style.top = '';
    el.style.height = '';
}

document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('.messages li').forEach(el => {
        const cls = el.classList.contains('error') ? 'error'
                  : el.classList.contains('warning') ? 'warning' : 'success';
        showToast(el.textContent, cls);
        el.remove();
    });

    document.querySelectorAll('[data-confirm]').forEach(btn => {
        btn.addEventListener('click', e => {
            if (!confirm(btn.dataset.confirm)) e.preventDefault();
        });
    });

    document.querySelectorAll('[data-modal-open]').forEach(btn => {
        btn.addEventListener('click', () => openModal(btn.dataset.modalOpen));
    });

    document.querySelectorAll('.modal-overlay').forEach(overlay => {
        overlay.querySelectorAll('[data-modal-close]').forEach(btn => {
            btn.addEventListener('click', () => closeModal(overlay));
        });
        overlay.addEventListener('click', e => {
            if (e.target === overlay) closeModal(overlay);
        });
    });

    document.addEventListener('keydown', e => {
        if (e.key === 'Escape') {
            document.querySelectorAll('.modal-overlay:not(.hidden)')
                .forEach(closeModal);
        }
    });

    const dropdowns = [
        ['user-menu-toggle', 'user-menu'],
        ['settings-menu-toggle', 'settings-menu'],
    ].map(([btnId, menuId]) => {
        const btn = document.getElementById(btnId);
        const menu = document.getElementById(menuId);
        if (!btn || !menu) return null;
        const close = () => {
            menu.classList.add('hidden');
            btn.setAttribute('aria-expanded', 'false');
        };
        btn.addEventListener('click', e => {
            e.stopPropagation();
            dropdowns.forEach(d => { if (d && d.btn !== btn) d.close(); });
            const closed = menu.classList.toggle('hidden');
            btn.setAttribute('aria-expanded', String(!closed));
        });
        return { btn, menu, close };
    }).filter(Boolean);

    if (dropdowns.length) {
        document.addEventListener('click', e => {
            dropdowns.forEach(({ btn, menu, close }) => {
                if (!menu.contains(e.target) && e.target !== btn) close();
            });
        });
        document.addEventListener('keydown', e => {
            if (e.key === 'Escape') dropdowns.forEach(({ close }) => close());
        });
    }

    // En modo touch (tablet), al enfocar un campo con el teclado en pantalla
    // abierto, súbelo a la vista para que el teclado no lo tape.
    document.addEventListener('focusin', e => {
        if (!document.body.classList.contains('touch-mode')) return;
        const el = e.target;
        if (!el.matches || !el.matches('input, select, textarea')) return;
        setTimeout(() => {
            el.scrollIntoView({ block: 'center', behavior: 'smooth' });
        }, 300);
    });
});
