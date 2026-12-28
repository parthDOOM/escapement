/** The foot of every page: who, what licence, and one line of the page's own. */
export default function Footer({ children }: { children?: React.ReactNode }) {
  return (
    <footer>
      <div className="wrap">
        <p>Escapement is an entry to the Jane Street protocol emulator competition, under the Apache 2.0 licence.</p>
        {children && <p>{children}</p>}
      </div>
    </footer>
  );
}
