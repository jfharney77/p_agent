function LaptopGlyph() {
  return (
    <svg viewBox="0 0 120 80" aria-hidden="true">
      <rect x="25" y="12" width="70" height="44" rx="3" fill="none" stroke="#9aa4ab" strokeWidth="3" />
      <rect x="30" y="17" width="60" height="34" fill="#3d6de4" opacity="0.35" />
      <path d="M15 62 L105 62 L98 56 L22 56 Z" fill="#9aa4ab" />
    </svg>
  )
}

function DesktopGlyph() {
  return (
    <svg viewBox="0 0 120 80" aria-hidden="true">
      <rect x="42" y="8" width="36" height="62" rx="3" fill="none" stroke="#9aa4ab" strokeWidth="3" />
      <circle cx="60" cy="20" r="4" fill="#9aa4ab" />
      <rect x="50" y="32" width="20" height="3" fill="#9aa4ab" />
      <rect x="50" y="40" width="20" height="3" fill="#9aa4ab" />
    </svg>
  )
}

function MonitorGlyph() {
  return (
    <svg viewBox="0 0 120 80" aria-hidden="true">
      <rect x="18" y="10" width="84" height="46" rx="3" fill="none" stroke="#9aa4ab" strokeWidth="3" />
      <rect x="23" y="15" width="74" height="36" fill="#3d6de4" opacity="0.35" />
      <rect x="54" y="56" width="12" height="10" fill="#9aa4ab" />
      <rect x="42" y="66" width="36" height="4" fill="#9aa4ab" />
    </svg>
  )
}

function WebcamGlyph() {
  return (
    <svg viewBox="0 0 120 80" aria-hidden="true">
      <circle cx="60" cy="34" r="22" fill="none" stroke="#9aa4ab" strokeWidth="3" />
      <circle cx="60" cy="34" r="10" fill="#3d6de4" opacity="0.5" />
      <path d="M52 56 L48 72 L72 72 L68 56" fill="none" stroke="#9aa4ab" strokeWidth="3" />
    </svg>
  )
}

const CATEGORIES = [
  { label: 'Laptops', glyph: <LaptopGlyph /> },
  { label: 'Desktops & AIOs', glyph: <DesktopGlyph /> },
  { label: 'Monitors', glyph: <MonitorGlyph /> },
  { label: 'PC Accessories', glyph: <WebcamGlyph /> },
]

export default function DellHome() {
  return (
    <section className="dell-home">
      <header className="dh-masthead">
        <img className="dh-logo" src="/dell_logo.png" alt="Dell Technologies" />
        <span className="dh-search">
          Search Dell
          <svg viewBox="0 0 20 20" aria-hidden="true">
            <circle cx="9" cy="9" r="6" fill="none" stroke="#636363" strokeWidth="2" />
            <line x1="13.5" y1="13.5" x2="18" y2="18" stroke="#636363" strokeWidth="2" />
          </svg>
        </span>
        <span className="dh-utilities">
          <span className="dh-va-link">✦ Virtual Assistant</span>
          <span>Sign In</span>
          <span>Contact Us</span>
          <span>US/EN</span>
          <span>Cart</span>
        </span>
      </header>

      <nav className="dh-nav">
        <span>Artificial Intelligence</span>
        <span>IT Infrastructure</span>
        <span>Computers &amp; Accessories</span>
        <span>Services</span>
        <span>Support</span>
        <span>Deals</span>
        <span>Financing</span>
        <span className="dh-premier">Dell Premier for Business</span>
      </nav>

      <div className="dh-body">
        <div className="dh-page">
          <div className="dh-assist-band">
            <h2>How can I help you today?</h2>
            <div className="dh-ask-pill">
              <span className="dh-sparkle">✦</span>
              <span className="dh-ask-text">Ask me about today's best deals.</span>
              <svg className="dh-mic" viewBox="0 0 20 20" aria-hidden="true">
                <rect x="7.5" y="2" width="5" height="10" rx="2.5" fill="#636363" />
                <path d="M4 10 a6 6 0 0 0 12 0" fill="none" stroke="#636363" strokeWidth="1.6" />
                <line x1="10" y1="16" x2="10" y2="18" stroke="#636363" strokeWidth="1.6" />
              </svg>
              <button type="button" className="dh-send" aria-label="Ask">→</button>
            </div>
            <div className="dh-pills">
              <button type="button">Show current deals</button>
              <button type="button">Find the best laptop for me</button>
              <button type="button">Track my order</button>
              <button type="button">Get technical support</button>
            </div>
            <p className="dh-legal">
              Please verify responses. <a href="#">Transparency Statement</a>
            </p>
          </div>

          <div className="dh-hero">
            <div className="dh-hero-copy">
              <p className="dh-hero-product">Dell 16 Plus</p>
              <h2>Unleash Your Creativity With AI</h2>
              <p>
                Copilot+ PCs combine powerful performance, built-in intelligence, and all-day
                battery life.
              </p>
              <div className="dh-hero-buttons">
                <button type="button" className="dh-btn-light">Learn More</button>
                <button type="button" className="dh-btn-outline">Shop Dell 16 Plus</button>
              </div>
            </div>
            <div className="dh-hero-visual">
              <span className="dh-copilot">
                <span className="dh-copilot-mark" aria-hidden="true">
                  <i /><i /><i /><i />
                </span>
                Copilot+PC
              </span>
              <svg className="dh-hero-laptop" viewBox="0 0 300 190" aria-hidden="true">
                <ellipse cx="150" cy="160" rx="130" ry="24" fill="#1d4a56" />
                <ellipse cx="150" cy="152" rx="130" ry="24" fill="#2a5b68" />
                <rect x="85" y="40" width="130" height="84" rx="4" fill="#c8ced2" />
                <rect x="91" y="46" width="118" height="72" fill="#0f2a3f" />
                <path d="M120 100 q18 -40 40 -18 q20 -34 30 -6 q-12 26 -38 20 q-24 10 -32 4z" fill="#3d6de4" />
                <path d="M150 82 q16 -26 30 -4 q-8 20 -30 4z" fill="#e6127d" opacity="0.8" />
                <path d="M70 124 L230 124 L242 138 L58 138 Z" fill="#dde1e4" />
                <rect x="132" y="126" width="36" height="5" rx="2" fill="#b8bec2" />
              </svg>
              <div className="dh-carousel">
                <span className="dh-carousel-nav">← <span>3/3</span> →</span>
                <span className="dh-carousel-pause">Pause ||</span>
              </div>
            </div>
          </div>

          <div className="dh-categories">
            {CATEGORIES.map((c) => (
              <figure key={c.label}>
                <figcaption>{c.label}</figcaption>
                <div className="dh-cat-tile">{c.glyph}</div>
              </figure>
            ))}
          </div>
        </div>

        <aside className="dh-panel">
          <header className="dh-panel-header">
            <span>✦ Virtual Assistant</span>
            <span className="dh-beta">BETA</span>
            <span className="dh-panel-icons">⤢ →</span>
          </header>
          <div className="dh-panel-body">
            <h2>How can I help you?</h2>
            <p>
              I can recommend products based on your needs, explain features, and provide
              comparisons. I can also help you find support and answer account-related questions.
            </p>
            <p className="dh-panel-legal">
              By using the Dell Virtual Assistant, you agree to the{' '}
              <a href="#">Dell Transparency Statement</a>. Responses are generated using AI so be
              sure to verify accuracy.
            </p>
            <p className="dh-panel-prompt">Select a topic or enter your specific information.</p>
            <div className="dh-topics">
              <button type="button">Tell me about XPS laptops</button>
              <button type="button">Check my order status</button>
              <button type="button">Get technical support</button>
            </div>
            <div className="dh-panel-footer">
              <div className="dh-ask-pill dh-ask-pill-panel">
                <span className="dh-ask-text">Ask me a question...</span>
                <svg className="dh-mic" viewBox="0 0 20 20" aria-hidden="true">
                  <rect x="7.5" y="2" width="5" height="10" rx="2.5" fill="#636363" />
                  <path d="M4 10 a6 6 0 0 0 12 0" fill="none" stroke="#636363" strokeWidth="1.6" />
                  <line x1="10" y1="16" x2="10" y2="18" stroke="#636363" strokeWidth="1.6" />
                </svg>
                <button type="button" className="dh-send" aria-label="Send">→</button>
              </div>
              <p className="dh-legal-dark">
                Please verify responses. <a href="#">Transparency Statement</a>
              </p>
            </div>
          </div>
        </aside>
      </div>
    </section>
  )
}
