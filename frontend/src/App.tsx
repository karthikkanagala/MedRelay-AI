import React, { Suspense, lazy } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { ThemeLangProvider } from "./context/ThemeLanguageContext";
import { Layout } from "./components/Layout";
import { LoadingPanel } from "./components/Badges";
import { LandingPage } from "./pages/LandingPage";
import { LoginPage } from "./pages/LoginPage";

const CommandCentrePage = lazy(() => import("./pages/CommandCentrePage").then((m) => ({ default: m.CommandCentrePage })));
const NetworkPage = lazy(() => import("./pages/NetworkPage").then((m) => ({ default: m.NetworkPage })));
const InventoryPage = lazy(() => import("./pages/InventoryPage").then((m) => ({ default: m.InventoryPage })));
const PredictivePage = lazy(() => import("./pages/PredictivePage").then((m) => ({ default: m.PredictivePage })));
const ExpiryShieldPage = lazy(() => import("./pages/ExpiryShieldPage").then((m) => ({ default: m.ExpiryShieldPage })));
const RedistributionPage = lazy(() => import("./pages/RedistributionPage").then((m) => ({ default: m.RedistributionPage })));
const EquityPage = lazy(() => import("./pages/EquityPage").then((m) => ({ default: m.EquityPage })));
const ProcurementPage = lazy(() => import("./pages/ProcurementPage").then((m) => ({ default: m.ProcurementPage })));
const CrisisTwinPage = lazy(() => import("./pages/CrisisTwinPage").then((m) => ({ default: m.CrisisTwinPage })));
const CopilotPage = lazy(() => import("./pages/CopilotPage").then((m) => ({ default: m.CopilotPage })));
const TrustStockPage = lazy(() => import("./pages/TrustStockPage").then((m) => ({ default: m.TrustStockPage })));
const ApprovalsPage = lazy(() => import("./pages/ApprovalsPage").then((m) => ({ default: m.ApprovalsPage })));
const AuditPage = lazy(() => import("./pages/AuditPage").then((m) => ({ default: m.AuditPage })));
const ImpactPage = lazy(() => import("./pages/ImpactPage").then((m) => ({ default: m.ImpactPage })));
const AtlasPage = lazy(() => import("./pages/AtlasPage").then((m) => ({ default: m.AtlasPage })));
const SettingsPage = lazy(() => import("./pages/SettingsPage").then((m) => ({ default: m.SettingsPage })));

const ProtectedRoutes: React.FC = () => {
  const { user, loading } = useAuth();
  if (loading) return <LoadingPanel label="Restoring session..." />;
  if (!user) return <Navigate to="/login" replace />;
  return (
    <Suspense fallback={<LoadingPanel label="Loading workspace module..." />}>
      <Layout />
    </Suspense>
  );
};

export const App: React.FC = () => (
  <ThemeLangProvider>
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<LandingPage />} />
          <Route path="/login" element={<LoginPage />} />
          <Route element={<ProtectedRoutes />}>
            <Route path="/command-centre" element={<CommandCentrePage />} />
            <Route path="/network" element={<NetworkPage />} />
            <Route path="/inventory" element={<InventoryPage />} />
            <Route path="/predictive" element={<PredictivePage />} />
            <Route path="/expiry-shield" element={<ExpiryShieldPage />} />
            <Route path="/redistribution" element={<RedistributionPage />} />
            <Route path="/equity" element={<EquityPage />} />
            <Route path="/procurement" element={<ProcurementPage />} />
            <Route path="/crisistwin" element={<CrisisTwinPage />} />
            <Route path="/copilot" element={<CopilotPage />} />
            <Route path="/truststock" element={<TrustStockPage />} />
            <Route path="/approvals" element={<ApprovalsPage />} />
            <Route path="/audit" element={<AuditPage />} />
            <Route path="/impact" element={<ImpactPage />} />
            <Route path="/atlas" element={<AtlasPage />} />
            <Route path="/settings" element={<SettingsPage />} />
          </Route>
          <Route path="*" element={<Navigate to="/command-centre" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  </ThemeLangProvider>
);

export default App;
