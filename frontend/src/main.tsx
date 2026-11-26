import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import "./index.css";
import { ThemeProvider } from "@/lib/theme";
import { DEV_PAGES, Layout } from "@/components/Layout";
import ChatPage from "@/pages/ChatPage";
import LibraryPage from "@/pages/LibraryPage";
import DocumentPage from "@/pages/DocumentPage";
import FactsPage from "@/pages/FactsPage";
import EvaluationPage from "@/pages/EvaluationPage";
import SettingsPage from "@/pages/SettingsPage";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider>
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<ChatPage />} />
          <Route path="documents" element={<LibraryPage />} />
          <Route path="document" element={<DocumentPage />} />
          {DEV_PAGES && (
            <>
              <Route path="facts" element={<FactsPage />} />
              <Route path="evaluation" element={<EvaluationPage />} />
              <Route path="settings" element={<SettingsPage />} />
            </>
          )}
          <Route path="*" element={<p className="text-muted">Page not found. <a className="underline" href="/">Back to the chat</a></p>} />
        </Route>
      </Routes>
    </BrowserRouter>
    </ThemeProvider>
  </StrictMode>,
);
