import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../hooks/useAuth';

export default function LoginPage() {
  const { isAuthenticated, login, register, loading, error } = useAuth();
  const navigate = useNavigate();

  const [mode, setMode]         = useState('login'); // 'login' | 'signup'
  const [name, setName]         = useState('');
  const [email, setEmail]       = useState('');
  const [password, setPassword] = useState('');
  const [localErr, setLocalErr] = useState('');

  useEffect(() => {
    if (isAuthenticated) navigate('/', { replace: true });
  }, [isAuthenticated, navigate]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLocalErr('');

    if (mode === 'signup' && name.trim().length < 2) {
      setLocalErr('Name must be at least 2 characters.');
      return;
    }
    if (password.length < 6) {
      setLocalErr('Password must be at least 6 characters.');
      return;
    }

    const result = mode === 'login'
      ? await login(email, password)
      : await register(name, email, password);

    if (result.ok) navigate('/', { replace: true });
  };

  const switchMode = () => {
    setMode(m => m === 'login' ? 'signup' : 'login');
    setLocalErr('');
  };

  const displayError = localErr || error;

  return (
    <div className="login-page">
      <div className="login-center-line" aria-hidden="true" />
      <div className="login-orb login-orb--gold" aria-hidden="true" />
      <div className="login-orb login-orb--jade" aria-hidden="true" />
      <div className="login-corner login-corner--tl" aria-hidden="true" />
      <div className="login-corner login-corner--br" aria-hidden="true" />

      <div className="login-card">
        {/* Eyebrow */}
        <p className="login-eyebrow">
          {mode === 'login' ? 'Welcome Back' : 'Begin Your Journey'}
        </p>

        {/* Brand */}
        <div className="login-brand">
          <h1 className="login-heading">Hành <em>Trình</em></h1>
          <span className="login-tagline">AI Travel Companion</span>
        </div>

        {/* Ornamental divider */}
        <div className="login-ornament" aria-hidden="true">
          <span className="login-ornament__line" />
          <span className="login-ornament__diamond" />
          <span className="login-ornament__line" />
        </div>

        {/* Tab toggle */}
        <div className="login-tabs">
          <button
            className={`login-tab${mode === 'login' ? ' login-tab--active' : ''}`}
            onClick={() => { setMode('login'); setLocalErr(''); }}
            type="button"
          >
            Sign In
          </button>
          <button
            className={`login-tab${mode === 'signup' ? ' login-tab--active' : ''}`}
            onClick={() => { setMode('signup'); setLocalErr(''); }}
            type="button"
          >
            Create Account
          </button>
        </div>

        {/* Form */}
        <form className="login-form" onSubmit={handleSubmit} noValidate>
          {mode === 'signup' && (
            <div className="login-field">
              <label className="login-label" htmlFor="auth-name">Full Name</label>
              <input
                id="auth-name"
                className="login-input"
                type="text"
                placeholder="Your name"
                value={name}
                onChange={e => setName(e.target.value)}
                autoComplete="name"
                required
              />
            </div>
          )}

          <div className="login-field">
            <label className="login-label" htmlFor="auth-email">Email</label>
            <input
              id="auth-email"
              className="login-input"
              type="email"
              placeholder="you@example.com"
              value={email}
              onChange={e => setEmail(e.target.value)}
              autoComplete="email"
              required
            />
          </div>

          <div className="login-field">
            <label className="login-label" htmlFor="auth-password">Password</label>
            <input
              id="auth-password"
              className="login-input"
              type="password"
              placeholder={mode === 'signup' ? 'Min. 6 characters' : '••••••••'}
              value={password}
              onChange={e => setPassword(e.target.value)}
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              required
            />
          </div>

          {displayError && (
            <p className="login-error" role="alert">{displayError}</p>
          )}

          <button
            className="btn-primary login-submit"
            type="submit"
            disabled={loading}
          >
            {loading
              ? <span className="login-submit__spinner" />
              : mode === 'login' ? 'Sign In →' : 'Create Account →'
            }
          </button>
        </form>

        {/* Switch mode */}
        <p className="login-switch">
          {mode === 'login' ? "Don't have an account?" : 'Already have an account?'}
          {' '}
          <button className="login-switch__link" onClick={switchMode} type="button">
            {mode === 'login' ? 'Sign up' : 'Sign in'}
          </button>
        </p>

        <p className="login-footnote">
          Your journeys. Your preferences. Remembered.
        </p>
      </div>
    </div>
  );
}
