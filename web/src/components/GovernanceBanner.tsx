"use client";

import { AlertTriangle, CheckCircle2 } from "lucide-react";

interface Props {
  signedOff?: boolean;
  signedOffBy?: string | null;
  signedOffAt?: string | null;
}

export function GovernanceBanner({ signedOff, signedOffBy, signedOffAt }: Props) {
  if (signedOff && signedOffBy) {
    return (
      <div className="bg-emerald-950 text-emerald-100 border-b border-emerald-800 px-4 py-2 text-xs flex items-center justify-between">
        <div className="flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
          <span>
            <strong>Examiner-Verified Review:</strong> Signed off by{" "}
            <span className="underline font-semibold">{signedOffBy}</span>
            {signedOffAt ? ` on ${new Date(signedOffAt).toLocaleString()}` : ""}.
          </span>
        </div>
        <span className="text-emerald-300/80 hidden sm:inline">
          AI Copilot Audit Trail Preserved
        </span>
      </div>
    );
  }

  return (
    <div className="bg-amber-950 text-amber-100 border-b border-amber-800 px-4 py-2 text-xs flex items-center justify-between">
      <div className="flex items-center gap-2">
        <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0" />
        <span>
          <strong>AI-Assisted Pre-Check — Not an Official Permit Determination.</strong>{" "}
          All automated findings and draft correction letters require authorized Plan Examiner verification and sign-off.
        </span>
      </div>
      <span className="text-amber-300 font-medium hidden md:inline">
        Seattle SDCI • SMC Title 23/25 Copilot
      </span>
    </div>
  );
}
