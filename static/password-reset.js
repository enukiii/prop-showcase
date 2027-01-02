(() => {
    const loginForm = document.querySelector('[data-login-form]');
    const loginCodeForm = document.querySelector('[data-login-code]');
    const requestForm = document.querySelector('[data-password-reset-request]');
    const confirmForm = document.querySelector('[data-password-reset-confirm]');
    const message = document.querySelector('[data-message]');
    if (!loginForm || !loginCodeForm || !requestForm || !confirmForm || !message) return;

    const apiOrigin = window.MANAGER_API_ORIGIN || window.location.origin;
    let challenge = null;

    function say(text) {
        message.textContent = text;
    }

    function showLogin() {
        challenge = null;
        requestForm.reset();
        confirmForm.reset();
        requestForm.hidden = true;
        confirmForm.hidden = true;
        loginCodeForm.hidden = true;
        loginForm.hidden = false;
        say('');
    }

    async function post(path, body) {
        let response;
        try {
            response = await fetch(`${apiOrigin}${path}`, {
                method: 'POST',
                headers: {'Content-Type': 'application/json', 'X-Requested-With': 'manager-ui'},
                credentials: 'same-origin',
                body: JSON.stringify(body),
            });
        } catch (error) {
            throw new Error('Cannot reach the manager API. Please try again later.');
        }
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.error || `Request failed (${response.status}).`);
        return data;
    }

    document.querySelector('[data-password-reset-open]').addEventListener('click', () => {
        challenge = null;
        loginForm.hidden = true;
        loginCodeForm.hidden = true;
        requestForm.hidden = false;
        confirmForm.hidden = true;
        say('');
        requestForm.elements.username.focus();
    });

    document.querySelectorAll('[data-password-reset-back]').forEach(button => {
        button.addEventListener('click', showLogin);
    });

    requestForm.addEventListener('submit', async event => {
        event.preventDefault();
        const button = requestForm.querySelector('[type="submit"]');
        button.disabled = true;
        try {
            const data = await post('/api/password-reset/request', {
                username: requestForm.elements.username.value.trim(),
            });
            if (typeof data.challenge !== 'string') throw new Error('Could not start password reset. Please try again.');
            challenge = data.challenge;
            requestForm.hidden = true;
            confirmForm.hidden = false;
            say('If the account has a verified email, a reset code will be sent. It expires in 10 minutes. If it does not arrive, contact an administrator.');
            confirmForm.elements.code.focus();
        } catch (error) {
            say(error.message);
        } finally {
            button.disabled = false;
        }
    });

    confirmForm.addEventListener('submit', async event => {
        event.preventDefault();
        const password = confirmForm.elements.password.value;
        if (password !== confirmForm.elements.confirm.value) {
            say('The passwords do not match.');
            return;
        }
        const button = confirmForm.querySelector('[type="submit"]');
        button.disabled = true;
        try {
            await post('/api/password-reset/confirm', {
                challenge,
                code: confirmForm.elements.code.value.trim(),
                new_password: password,
            });
            const username = requestForm.elements.username.value.trim();
            showLogin();
            loginForm.elements.username.value = username;
            say('Password reset. You can now log in with your new password.');
            loginForm.elements.password.focus();
        } catch (error) {
            say(error.message);
        } finally {
            button.disabled = false;
        }
    });
})();
