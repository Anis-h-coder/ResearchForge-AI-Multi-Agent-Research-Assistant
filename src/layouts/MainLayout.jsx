
import Sidebar from "../components/Sidebar";
import Topbar from "../components/Topbar";

export default function MainLayout({ children }) {
  return (
    <div className="min-h-screen bg-[#f8f9fc] flex">
      <div className="hidden lg:block shrink-0">
        <Sidebar />
      </div>

      <main className="flex-1 min-w-0">
        <Topbar />

        <div className="w-full min-w-0 p-5 md:p-7 lg:p-8">
          {children}
        </div>
      </main>
    </div>
  );
}
