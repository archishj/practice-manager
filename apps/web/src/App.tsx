import { NavLink, Route, Routes } from "react-router-dom";
import Placeholder from "./pages/Placeholder";
import Today from "./pages/Today";

const NAV = [
  { to: "/", label: "Today" },
  { to: "/calendar", label: "Calendar" },
  { to: "/clients", label: "Clients" },
  { to: "/notes", label: "Session Notes" },
  { to: "/billing", label: "Billing" },
  { to: "/resources", label: "Resources" },
  { to: "/settings", label: "Settings" },
];

export default function App() {
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">Practice Manager</div>
        <nav>
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === "/"}
              className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-foot muted">Phase 0 · Foundation</div>
      </aside>
      <main className="content">
        <Routes>
          <Route path="/" element={<Today />} />
          <Route path="*" element={<Placeholder />} />
        </Routes>
      </main>
    </div>
  );
}
