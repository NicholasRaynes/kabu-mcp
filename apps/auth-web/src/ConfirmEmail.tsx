import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";

import { AuthCard } from "@/components/AuthCard";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { safeRedirectPath, supabase } from "./supabase";

/**
 * Landing page for the email confirmation link. The one-time token is only
 * consumed here (client-side), so mail scanners that prefetch the link with a
 * plain GET cannot burn it.
 */
export function ConfirmEmail() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const tokenHash = params.get("token_hash");
  const next = safeRedirectPath(params.get("next"));

  const [error, setError] = useState<string | null>(null);
  // StrictMode runs effects twice in dev; the token is single-use.
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;

    if (!tokenHash) {
      setError("Missing confirmation token.");
      return;
    }
    const hash = tokenHash;

    async function verify() {
      const { error } = await supabase.auth.verifyOtp({ token_hash: hash, type: "email" });
      if (error) {
        setError(error.message);
        return;
      }
      navigate(next, { replace: true });
    }

    verify();
  }, [tokenHash, next, navigate]);

  if (error) {
    return (
      <AuthCard
        title="Confirmation failed"
        footer={
          <Button type="button" variant="link" className="h-auto p-0" onClick={() => navigate("/login")}>
            Back to sign in
          </Button>
        }
      >
        <Alert variant="destructive">
          <AlertDescription className="text-destructive">{error}</AlertDescription>
        </Alert>
      </AuthCard>
    );
  }

  return (
    <AuthCard>
      <div className="flex items-center justify-center gap-2 text-sm text-muted-foreground">
        <Spinner />
        Confirming your email...
      </div>
    </AuthCard>
  );
}
