import { createRoot } from "react-dom/client";
import Admin from "./Admin";
import App from "./App";
import "./style.css";

const isAdmin = window.location.pathname.replace(/\/+$/, "") === "/user";
createRoot(document.getElementById("root")!).render(isAdmin ? <Admin /> : <App />);
