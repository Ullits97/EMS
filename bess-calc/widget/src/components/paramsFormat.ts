export const DSO_LABEL: Record<string, string> = { n1: "N1", radius: "Radius", cerius: "Cerius" };

import { num } from "../format";

export const fmtNum = (v: number): string => num(v, 2);
