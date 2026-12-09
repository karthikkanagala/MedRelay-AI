import React from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { ThemeLangProvider } from "./context/ThemeLanguageContext";
import { Layout } from "./components/Layout";
import { LoadingPanel } from "./components/Badges";
import { LandingPage } from "./pages/LandingPage";
import { LoginPage } from "./pages/LoginPage";
import { CommandCentrePage } from "./pages/CommandCentrePage";
import { NetworkPage } from "./pages/NetworkPage";
import { InventoryPage } from "./pages/InventoryPage";
import { PredictivePage } from "./pages/PredictivePage";
import { ExpiryShieldPage } from "./pages/ExpiryShieldPage";
import { RedistributionPage } from "./pages/RedistributionPage";
import { EquityPage } from "./pages/EquityPage";
import { ProcurementPage } from "./pages/ProcurementPage";
import { CrisisTwinPage } from "./pages/CrisisTwinPage";
import { CopilotPage } from "./pages/CopilotPage";
import { TrustStockPage } from "./pages/TrustStockPage";
import { ApprovalsPage } from "./pages/ApprovalsPage";
import { AuditPage } from "./pages/AuditPage";
import { ImpactPage } from "./pages/ImpactPage";
import { AtlasPage } from "./pages/AtlasPage";
import { SettingsPage } from "./pages/SettingsPage";

const ProtectedRoutes: React.FC = () => {
  const { user, loading } = useAuth();
  if (loading) return <LoadingPanel label="Restoring session..." />;
  if (!user) return <Navigate to="/login" replace />;
  return <Layout />;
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
