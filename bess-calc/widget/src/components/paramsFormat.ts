export const DSO_LABEL: Record<string, string> = { n1: "N1", radius: "Radius", cerius: "Cerius" };

export const fmtNum = (v: number): string =>
  v.toLocaleString("da-DK", { maximumFractionDigits: 2 });
