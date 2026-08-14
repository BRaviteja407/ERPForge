import { NavLink } from "react-router-dom";
import {
  Hammer, ListTree, History, Database, Network, Info, Settings,
} from "lucide-react";

const navItems = [
  { to: "/generate",  icon: Hammer,   label: "Generate"  },
  { to: "/runs",      icon: History,  label: "Runs"      },
  { to: "/schema",    icon: Database, label: "Schema"    },
  { to: "/erd",       icon: Network,  label: "ERD"       },
  { to: "/registry",  icon: ListTree, label: "Registry"  },
  { to: "/settings",  icon: Settings, label: "Settings"  },
  { to: "/about",     icon: Info,     label: "About"     },
];

export default function Sidebar() {
  return (
    <aside className="w-56 bg-forge-900 text-white flex flex-col shrink-0">
      <div className="px-5 py-5 border-b border-forge-700">
        <div className="font-bold text-lg tracking-tight">ERPForge</div>
        <div className="text-forge-300 text-xs mt-0.5">D365 → SAP CFIN, automated.</div>
      </div>
      <nav className="flex-1 py-3 space-y-0.5 px-2">
        {navItems.map(({ to, icon: Icon, label }) => (
          <NavLink
            key={to}
            to={to}
            className={({ isActive }) =>
              `flex items-center gap-3 px-3 py-2 rounded-md text-sm transition ${
                isActive
                  ? "bg-forge-700 text-white font-medium"
                  : "text-forge-300 hover:bg-forge-800 hover:text-white"
              }`
            }
          >
            <Icon className="w-4 h-4 shrink-0" />
            {label}
          </NavLink>
        ))}
      </nav>
    </aside>
  );
}
