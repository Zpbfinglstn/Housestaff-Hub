import { Logo } from './Logo';
import { PhiNotice } from '../ui';

/** The centred page used before anyone is signed in. */
export default function SignedOutLayout({ subtitle, children }) {
  return (
    <main className="flex min-h-dvh items-center justify-center px-4 py-10">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex items-center gap-3">
          <Logo className="h-10 w-10" />
          <div>
            <h1 className="text-lg font-semibold leading-tight tracking-tight">Housestaff Hub</h1>
            <p className="text-sm text-muted">{subtitle}</p>
          </div>
        </div>
        {children}
        <PhiNotice className="mt-4" />
      </div>
    </main>
  );
}
