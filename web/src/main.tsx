import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, NavLink, Route, Routes, useMatch } from "react-router-dom";
import { UpdateBanner } from "./components/UpdateBanner";
import { HorizonProvider, OfflineBanner } from "./components/Common";
import { AssetView } from "./screens/Asset";
import { IdeasScreen } from "./screens/Ideas";
import { RecordScreen } from "./screens/Record";
import { SportMatchScreen, SportScreen } from "./screens/Sport";
import { StatusScreen } from "./screens/Status";
import { PickAsset, TodayList } from "./screens/Today";
import "@fontsource/atkinson-hyperlegible/latin-400.css";
import "@fontsource/atkinson-hyperlegible/latin-700.css";
import "@fontsource-variable/bricolage-grotesque/opsz.css";
import "@fontsource/vazirmatn/arabic-600.css";
import "./styles.css";


const icons = {
  today: <path d="M12 3v2M5.6 5.6l1.4 1.4M3 12h2M18.4 5.6 17 7M21 12h-2M8 16a4 4 0 1 1 8 0M3 20h18" />,
  ideas: <path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z" />,
  sport: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7l4 3-1.5 4.5h-5L8 10z M12 3v4 M16 10l4.5-1.5 M14.5 14.5l2.5 4 M9.5 14.5l-2.5 4 M8 10L3.5 8.5" />
    </>
  ),
  record: <path d="M4 20V11M10 20V5M16 20v-6M3 20h18" />,
  status: <path d="M4 7h10M18 7h2M4 17h4M12 17h8M14 4v6M8 14v6" />,
};

function Nav() {
  const assetMatch = useMatch("/asset/:symbol");
  return (
    <nav className="nav" aria-label="Main">
      <div className="rail-mark" aria-hidden="true">
        <span lang="fa">فانوس</span>
        <span>Fanoos</span>
      </div>
      {(
        [
          ["/", "Today", icons.today],
          ["/ideas", "Ideas", icons.ideas],
          ["/sport", "Sport", icons.sport],
          ["/record", "Record", icons.record],
          ["/status", "Status", icons.status],
        ] as const
      ).map(([to, label, icon]) => (
        <NavLink key={to} to={to} end={to !== "/"} className={({ isActive }) => (isActive || (to === "/" && assetMatch) ? "active" : "")}>
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" aria-hidden="true">
            {icon}
          </svg>
          <span>{label}</span>
        </NavLink>
      ))}
    </nav>
  );
}

function Split({ detail, active }: { detail: React.ReactNode; active: boolean }) {
  return (
    <div className={`split${active ? " detail-active" : ""}`}>
      <div className="split-list">
        <TodayList />
      </div>
      <div className="split-detail">{detail}</div>
    </div>
  );
}

function App() {
  return (
    <HorizonProvider>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <div className="app">
        <Nav />
        <main id="main">
          <UpdateBanner />
          <OfflineBanner />
          <Routes>
            <Route path="/" element={<Split detail={<PickAsset />} active={false} />} />
            <Route path="/asset/:symbol" element={<Split detail={<AssetView />} active />} />
            <Route path="/ideas" element={<IdeasScreen />} />
            <Route path="/sport" element={<SportScreen />} />
            <Route path="/sport/match/:id" element={<SportMatchScreen />} />
            <Route path="/record" element={<RecordScreen />} />
            <Route path="/status" element={<StatusScreen />} />
            <Route path="*" element={<Split detail={<PickAsset />} active={false} />} />
          </Routes>
        </main>
      </div>
    </HorizonProvider>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>,
);
