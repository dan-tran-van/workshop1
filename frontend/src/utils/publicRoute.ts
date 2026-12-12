import { useEffect, useState } from "react";

export type PublicRouteName = "landing" | "pricing" | "signup" | "login";

export type PublicRoute = {
  name: PublicRouteName;
  params: URLSearchParams;
};

export function parseHash(hash: string): PublicRoute {
  const cleaned = hash.replace(/^#\/?/, "");
  const [path, query = ""] = cleaned.split("?");
  const params = new URLSearchParams(query);
  switch (path) {
    case "pricing":
      return { name: "pricing", params };
    case "signup":
      return { name: "signup", params };
    case "login":
      return { name: "login", params };
    default:
      return { name: "landing", params };
  }
}

export function navigate(to: string): void {
  const target = to.startsWith("#") ? to : `#${to.startsWith("/") ? to : `/${to}`}`;
  if (window.location.hash === target) return;
  window.location.hash = target;
  window.scrollTo({ top: 0 });
}

export function usePublicRoute(): PublicRoute {
  const [route, setRoute] = useState<PublicRoute>(() => parseHash(window.location.hash));
  useEffect(() => {
    const onChange = () => setRoute(parseHash(window.location.hash));
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}
