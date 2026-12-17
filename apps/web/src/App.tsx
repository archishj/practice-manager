import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { NavLink, Navigate, Route, Routes, useNavigate } from "react-router-dom";
import { fetchMe, logout } from "./api/auth";
import CalendarPage from "./pages/calendar/CalendarPage";
import BillingPage from "./pages/billing/BillingPage";
import ClientDetail from "./pages/clients/ClientDetail";
import ClientNew from "./pages/clients/ClientNew";
import ClientsList from "./pages/clients/ClientsList";
import LibraryPage from "./pages/resources/LibraryPage";
import Login from "./pages/Login";
import NotesPage from "./pages/notes/NotesPage";
import Placeholder from "./pages/Placeholder";
import SettingsPage from "./pages/settings/SettingsPage";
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
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  // Auth state: who we are, and whether this session has completed MFA.
  const meQuery = useQuery({
    queryKey: ["me"],
    queryFn: fetchMe,
    retry: false,
    staleTime: 60_000,
  });

  const logoutMutation = useMutation({
    mutationFn: () => logout(),
    onSettled: async () => {
      queryClient.clear();
      navigate("/login");
    },
  });

  // No session at all → only the login screen exists
  if (meQuery.isError) {
    return (
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    );
  }

  if (meQuery.isLoading) {
    return <div className="splash">Loading Practice Manager…</div>;
  }

  const me = meQuery.data;
  if (!me) {
    return <div className="splash">Loading Practice Manager…</div>;
  }

  // Session exists but MFA is pending (e.g. refresh mid-login) → resume at the token step
  if (!me.is_verified) {
    return <Login initialMode="verify" />;
  }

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
        <div className="user-card">
          <div className="user-name">{me.first_name || me.username}</div>
          <div className="muted small">{me.role?.toLowerCase().replace(/_/g, " ")}</div>
          <button className="btn-ghost" onClick={() => logoutMutation.mutate()}>
            Log out
          </button>
        </div>
        <div className="sidebar-foot muted">Phases 0–6 · complete</div>
      </aside>
      <main className="content">
        <Routes>
          <Route path="/" element={<Today />} />
          <Route path="/calendar" element={<CalendarPage />} />
          <Route path="/clients" element={<ClientsList />} />
          <Route path="/clients/new" element={<ClientNew />} />
          <Route path="/clients/:id" element={<ClientDetail />} />
          <Route path="/notes" element={<NotesPage />} />
          <Route path="/billing" element={<BillingPage />} />
          <Route path="/resources" element={<LibraryPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<Placeholder />} />
        </Routes>
      </main>
    </div>
  );
}
