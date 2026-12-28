import { createRoot } from "react-dom/client";
import WatchApp from "./WatchApp";
import { storedTheme } from "../lib/util";
import "../styles.css";
import "./watch.css";

const saved = storedTheme();
if (saved === "light" || saved === "dark") document.documentElement.setAttribute("data-theme", saved);

createRoot(document.getElementById("root")!).render(<WatchApp />);
