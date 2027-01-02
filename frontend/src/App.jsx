import React from 'react';
import { BrowserRouter as Router, Routes, Route, Navigate, useLocation, useSearchParams } from 'react-router-dom';
import { Toaster } from 'react-hot-toast';
import { GlobalStyle } from './styles/GlobalStyles';
import { AuthProvider, useAuth } from './context/AuthContext';
import { CartProvider } from './context/CartContext';
import { ShopConfigProvider, useShopConfig } from './context/ShopConfigContext';
import Layout from './components/Layout';

// Pages
import Home from './pages/Home';
import Products from './pages/Products';
import ProductDetail from './pages/ProductDetail';
import Cart from './pages/Cart';
import Checkout from './pages/Checkout';
import Orders from './pages/Orders';
import OrderDetail from './pages/OrderDetail';
import OrderSuccess from './pages/OrderSuccess';
import Login from './pages/Login';
import Register from './pages/Register';
import Contact from './pages/Contact';
import FAQ from './pages/FAQ';
import Refund from './pages/Refund';
import Events from './pages/Events';
import EventDetail from './pages/EventDetail';
import ForgotPassword from './pages/ForgotPassword';
import ResetPassword from './pages/ResetPassword';
import NotFound from './pages/NotFound';
import Dashboard from './pages/Dashboard';
import OnsitePurchase from './pages/OnsitePurchase';
import Console from './pages/Console';
import UserManagement from './pages/UserManagement';
import StaffActivity from './pages/StaffActivity';
import OrderLookup from './pages/OrderLookup';
import EventManagement from './pages/EventManagement';
import EventManagementDetail from './pages/EventManagementDetail';
import EventManagementEdit from './pages/EventManagementEdit';
import EventGroupDetail from './pages/EventGroupDetail';
import GuideEventDetail from './pages/GuideEventDetail';
import GuideEventGroupDetail from './pages/GuideEventGroupDetail';
import FeedbackForm from './pages/FeedbackForm';
import FormManagement from './pages/FormManagement';
import FormBuilder from './pages/FormBuilder';
import FormResponses from './pages/FormResponses';
import Donate from './pages/Donate';
import DonationSuccess from './pages/DonationSuccess';
import { trackPageView } from './utils/analytics';
import { buildLoginRedirectPath } from './utils/authRedirect';

const ScrollToTop = () => {
  const { pathname } = useLocation();
  React.useEffect(() => { window.scrollTo(0, 0); }, [pathname]);
  return null;
};

const PageViewTracker = () => {
  const { pathname } = useLocation();
  React.useEffect(() => { trackPageView(pathname); }, [pathname]);
  return null;
};

const ShopOpenOnly = ({ children }) => {
  const { shopOpen } = useShopConfig();
  if (!shopOpen) return <Navigate to="/" replace />;
  return children;
};

const RequireAuth = ({ children }) => {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return null;
  if (!user) {
    const next = location.pathname + location.search + location.hash;
    return <Navigate to={buildLoginRedirectPath(next)} replace />;
  }
  return children;
};

// Order detail is reachable either as a signed-in user browsing their orders,
// or anonymously via a collection-access link (?id=<uuid>). When a valid-looking
// access id is present we bypass the shop-open and auth guards so the link works
// regardless of login state or whether the shop is currently open — the backend
// still validates the id before returning the order.
const OrderDetailRoute = () => {
  const [searchParams] = useSearchParams();
  if (searchParams.get('id')) {
    return <OrderDetail />;
  }
  return (
    <ShopOpenOnly>
      <RequireAuth>
        <OrderDetail />
      </RequireAuth>
    </ShopOpenOnly>
  );
};

const StaffOnly = ({ children }) => {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return null;
  if (!user) {
    const next = location.pathname + location.search + location.hash;
    return <Navigate to={buildLoginRedirectPath(next)} replace />;
  }
  if (!user.is_staff) return <Navigate to="/" replace />;
  return children;
};

const SuperuserOnly = ({ children }) => {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return null;
  if (!user) {
    const next = location.pathname + location.search + location.hash;
    return <Navigate to={buildLoginRedirectPath(next)} replace />;
  }
  if (!user.is_superuser) return <Navigate to="/" replace />;
  return children;
};

const EventsGroupOnly = ({ children }) => {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return null;
  if (!user) {
    const next = location.pathname + location.search + location.hash;
    return <Navigate to={buildLoginRedirectPath(next)} replace />;
  }
  const allowed = user.is_superuser || (user.groups && user.groups.includes('Events'));
  if (!allowed) return <Navigate to="/console" replace />;
  return children;
};

const MerchSalesOnly = ({ children }) => {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return null;
  if (!user) {
    const next = location.pathname + location.search + location.hash;
    return <Navigate to={buildLoginRedirectPath(next)} replace />;
  }
  const allowed = user.is_superuser || (user.groups && (user.groups.includes('Merch Sales') || user.groups.includes('Merch Management')));
  if (!allowed) return <Navigate to="/console" replace />;
  return children;
};

const MerchManagementOnly = ({ children }) => {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return null;
  if (!user) {
    const next = location.pathname + location.search + location.hash;
    return <Navigate to={buildLoginRedirectPath(next)} replace />;
  }
  const allowed = user.is_superuser || (user.groups && user.groups.includes('Merch Management'));
  if (!allowed) return <Navigate to="/console" replace />;
  return children;
};

function App() {
  return (
    <Router>
        <ScrollToTop />
        <PageViewTracker />
        <GlobalStyle />
        <ShopConfigProvider>
        <AuthProvider>
          <CartProvider>
            <Layout>
              <Routes>
                <Route path="/" element={<Home />} />
                <Route path="/products" element={<Products />} />
                <Route path="/products/:id" element={<ProductDetail />} />
                <Route path="/cart" element={<ShopOpenOnly><Cart /></ShopOpenOnly>} />
                <Route path="/checkout" element={<ShopOpenOnly><Checkout /></ShopOpenOnly>} />
                <Route path="/orders" element={<ShopOpenOnly><RequireAuth><Orders /></RequireAuth></ShopOpenOnly>} />
                <Route path="/orders/:orderNumber" element={<OrderDetailRoute />} />
                <Route path="/order-success" element={<ShopOpenOnly><OrderSuccess /></ShopOpenOnly>} />
                <Route path="/login" element={<Login />} />
                <Route path="/register" element={<Register />} />
                <Route path="/forgot-password" element={<ForgotPassword />} />
                <Route path="/reset-password" element={<ResetPassword />} />
                <Route path="/contact" element={<Contact />} />
                <Route path="/faq" element={<FAQ />} />
                <Route path="/refund" element={<Refund />} />
                <Route path="/events" element={<Events />} />
                <Route path="/events/:id" element={<EventDetail />} />
                <Route path="/donate" element={<Donate />} />
                <Route path="/donate/success" element={<DonationSuccess />} />
                <Route path="/console" element={<StaffOnly><Console /></StaffOnly>} />
                <Route path="/console/users" element={<SuperuserOnly><UserManagement /></SuperuserOnly>} />
                <Route path="/console/activity" element={<SuperuserOnly><StaffActivity /></SuperuserOnly>} />
                <Route path="/console/analytics" element={<MerchManagementOnly><Dashboard /></MerchManagementOnly>} />
                <Route path="/console/onsite-purchase" element={<MerchSalesOnly><OnsitePurchase /></MerchSalesOnly>} />
                <Route path="/console/order-lookup" element={<MerchSalesOnly><OrderLookup /></MerchSalesOnly>} />
                <Route path="/console/order-lookup/:number" element={<MerchSalesOnly><OrderLookup /></MerchSalesOnly>} />
                <Route path="/console/events" element={<EventsGroupOnly><EventManagement /></EventsGroupOnly>} />
                <Route path="/console/events/new" element={<EventsGroupOnly><EventManagementEdit /></EventsGroupOnly>} />
                <Route path="/console/events/:id" element={<EventsGroupOnly><EventManagementDetail /></EventsGroupOnly>} />
                <Route path="/console/events/:id/edit" element={<EventsGroupOnly><EventManagementEdit /></EventsGroupOnly>} />
                <Route path="/console/event-groups/:id" element={<EventsGroupOnly><EventGroupDetail /></EventsGroupOnly>} />
                <Route path="/console/forms" element={<EventsGroupOnly><FormManagement /></EventsGroupOnly>} />
                <Route path="/console/forms/new" element={<EventsGroupOnly><FormBuilder /></EventsGroupOnly>} />
                <Route path="/console/forms/:id" element={<EventsGroupOnly><FormResponses /></EventsGroupOnly>} />
                <Route path="/console/forms/:id/edit" element={<EventsGroupOnly><FormBuilder /></EventsGroupOnly>} />
                <Route path="/forms/:slug" element={<FeedbackForm />} />
                <Route path="/forms/:slug/:token" element={<FeedbackForm />} />
                <Route path="/event/:token" element={<GuideEventDetail />} />
                <Route path="/event-group/:token" element={<GuideEventGroupDetail />} />
                <Route path="*" element={<NotFound />} />
              </Routes>
            </Layout>
            <Toaster
              position="bottom-right"
              toastOptions={{
                duration: 4000,
                style: {
                  background: '#fff',
                  color: '#333',
                  border: '1px solid #e1e1e1',
                  borderRadius: '8px',
                  boxShadow: '0 4px 12px rgba(0, 0, 0, 0.15)',
                },
                success: {
                  iconTheme: {
                    primary: 'var(--success)',
                    secondary: '#fff',
                  },
                },
                error: {
                  iconTheme: {
                    primary: 'var(--danger)',
                    secondary: '#fff',
                  },
                },
              }}
            />
          </CartProvider>
        </AuthProvider>
        </ShopConfigProvider>
      </Router>
  );
}

export default App;
