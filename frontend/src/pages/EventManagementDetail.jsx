import React, { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import styled from 'styled-components';
import toast from 'react-hot-toast';
import { consoleEventService } from '../services/consoleEvents';
import { consoleActivityService } from '../services/consoleActivity';
import ActivityList from '../components/ActivityList';
import { Copy, RefreshCw, Mail } from 'lucide-react';
import HelpModal from '../components/HelpModal';
import RichTextEditor from '../components/RichTextEditor';
import { checkpointMark, CheckpointButton, CheckpointStatus } from '../components/ParticipantInfo';

// ─── Layout ──────────────────────────────────────────────────────────────────

const Page = styled.div`
  max-width: 980px;
  margin: 2rem auto;
  padding: 0 1rem 4rem;
`;

const BackLink = styled(Link)`
  font-size: 0.85rem;
  color: var(--text-secondary);
  text-decoration: none;
  &:hover { text-decoration: underline; }
`;

const HeaderRow = styled.div`
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 1rem;
  margin: 0.3rem 0 1.5rem;
  flex-wrap: wrap;
`;

const TitleBlock = styled.div``;

const Title = styled.h1`
  font-size: 1.4rem;
  font-weight: 700;
  margin: 0 0 0.3rem;
`;

const MetaLine = styled.div`
  font-size: 0.85rem;
  color: var(--text-secondary);
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem 1rem;
  align-items: center;
`;

const ActivityTitle = styled.h2`
  font-size: 1rem;
  font-weight: 600;
  margin: 2rem 0 0.5rem;
`;

const EditorsLine = styled.p`
  font-size: 0.8rem;
  color: var(--text-secondary);
  margin: 0.4rem 0 0;
`;

const Actions = styled.div`
  display: flex;
  gap: 0.5rem;
  flex-shrink: 0;
  flex-wrap: wrap;
`;

// ─── Stats ───────────────────────────────────────────────────────────────────

const StatsRow = styled.div`
  display: flex;
  gap: 0.75rem;
  flex-wrap: wrap;
  margin-bottom: 1.5rem;
`;

const StatCard = styled.div`
  flex: 1;
  min-width: 100px;
  background: #fff;
  border: 1px solid #e5e7eb;
  border-radius: 8px;
  padding: 0.75rem 1rem;
  text-align: center;
`;

const StatNum = styled.div`
  font-size: 1.6rem;
  font-weight: 700;
  color: ${p => p.$color || 'var(--text-primary)'};
  line-height: 1.2;
`;

const StatLabel = styled.div`
  font-size: 0.72rem;
  font-weight: 500;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--text-secondary);
  margin-top: 0.2rem;
`;

// ─── Guide link ──────────────────────────────────────────────────────────────

const GuideLinkBox = styled.div`
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 0.75rem 1rem;
  margin-bottom: 1.5rem;
  display: flex;
  align-items: center;
  gap: 0.75rem;
  flex-wrap: wrap;
`;

const GuideLinkLabel = styled.span`
  font-size: 0.72rem;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.07em;
  color: var(--text-secondary);
  flex-shrink: 0;
`;

const GuideLinkUrl = styled.span`
  flex: 1;
  font-size: 0.8rem;
  font-family: monospace;
  color: #374151;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  min-width: 0;
`;

const GuideLinkActions = styled.div`
  display: flex;
  gap: 0.4rem;
  flex-shrink: 0;
`;

// ─── Table ───────────────────────────────────────────────────────────────────

const TableCard = styled.div`
  background: #fff;
  border: 1px solid #e5e7eb;
  border-radius: 8px;
  overflow: hidden;
  margin-bottom: 1.25rem;
`;

const TableScroll = styled.div`
  overflow-x: auto;
`;

const TableCardHeader = styled.div`
  padding: 0.75rem 1rem;
  border-bottom: 1px solid #e5e7eb;
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: #fafafa;
`;

const TableCardTitle = styled.div`
  font-weight: 600;
  font-size: 0.875rem;
`;

const Table = styled.table`
  width: 100%;
  border-collapse: collapse;
  font-size: 0.84rem;
`;

const Th = styled.th`
  text-align: left;
  padding: 0.45rem 0.75rem;
  font-size: 0.73rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--text-secondary);
  background: #f9fafb;
  border-bottom: 1px solid #e5e7eb;
  white-space: nowrap;
  ${p => p.$mobileHide && '@media (max-width: 640px) { display: none; }'}
`;

const Td = styled.td`
  padding: 0.55rem 0.75rem;
  border-bottom: 1px solid #f3f4f6;
  vertical-align: top;
  ${p => p.$mobileHide && '@media (max-width: 640px) { display: none; }'}
`;

const Tr = styled.tr`
  background: ${p => p.$sub ? '#fafbfc' : '#fff'};
  &:last-child td { border-bottom: none; }
  &:hover { background: ${p => p.$sub ? '#f3f6f9' : '#fafafa'}; }
  ${p => p.$clickable && '@media (max-width: 640px) { cursor: pointer; &:active { background: #eef2f7; } }'}
`;

// ─── Badges & buttons ────────────────────────────────────────────────────────

const Badge = styled.span`
  font-size: 0.7rem;
  font-weight: 600;
  padding: 0.15rem 0.5rem;
  border-radius: 999px;
  white-space: nowrap;
  background: ${p =>
    p.$v === 'green' ? '#dcfce7' :
    p.$v === 'red' ? '#fee2e2' :
    p.$v === 'yellow' ? '#fef9c3' :
    p.$v === 'blue' ? '#dbeafe' :
    p.$v === 'purple' ? '#ede9fe' :
    '#f3f4f6'};
  color: ${p =>
    p.$v === 'green' ? '#15803d' :
    p.$v === 'red' ? '#b91c1c' :
    p.$v === 'yellow' ? '#854d0e' :
    p.$v === 'blue' ? '#1d4ed8' :
    p.$v === 'purple' ? '#6d28d9' :
    '#374151'};
`;

const Btn = styled.button`
  padding: 0.28rem 0.6rem;
  border-radius: 5px;
  font-size: 0.77rem;
  font-weight: 500;
  cursor: pointer;
  border: 1px solid transparent;
  white-space: nowrap;
  &:disabled { opacity: 0.5; cursor: not-allowed; }
`;

const PrimaryBtn = styled(Btn)`
  background: var(--link-text);
  color: #fff;
  &:hover:not(:disabled) { opacity: 0.85; }
`;

const SecondaryBtn = styled(Btn)`
  background: #fff;
  border-color: #d1d5db;
  color: var(--text-primary);
  &:hover:not(:disabled) { background: #f9fafb; }
`;

const GreenBtn = styled(Btn)`
  background: #dcfce7;
  border-color: #86efac;
  color: #15803d;
  &:hover:not(:disabled) { background: #bbf7d0; }
`;

const DangerBtn = styled(Btn)`
  background: #fee2e2;
  border-color: #fca5a5;
  color: #b91c1c;
  &:hover:not(:disabled) { background: #fecaca; }
`;

const Button = styled.button`
  padding: 0.5rem 1rem;
  border-radius: 6px;
  font-size: 0.875rem;
  font-weight: 500;
  cursor: pointer;
  border: 1px solid transparent;
  &:disabled { opacity: 0.5; cursor: not-allowed; }
`;

const SecondaryButton = styled(Button)`
  background: #fff;
  border-color: #d1d5db;
  color: var(--text-primary);
  &:hover:not(:disabled) { background: #f9fafb; }
`;

const LoadingText = styled.div`
  text-align: center;
  padding: 3rem;
  color: var(--text-secondary);
`;

// ─── Mobile modal ─────────────────────────────────────────────────────────────

const ModalOverlay = styled.div`
  position: fixed;
  inset: 0;
  background: rgba(0,0,0,0.45);
  z-index: 1000;
  display: flex;
  align-items: flex-end;
  @media (min-width: 641px) {
    align-items: center;
    justify-content: center;
  }
`;

const ModalDialog = styled.div`
  background: #fff;
  width: 100%;
  max-height: 90vh;
  border-radius: 16px 16px 0 0;
  overflow-y: auto;
  @media (min-width: 641px) {
    width: 480px;
    max-height: 85vh;
    border-radius: 12px;
  }
`;

const ModalHeader = styled.div`
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  padding: 1rem 1rem 0.75rem;
  border-bottom: 1px solid #e5e7eb;
  position: sticky;
  top: 0;
  background: #fff;
  z-index: 1;
`;

const ModalTitle = styled.div`
  font-weight: 700;
  font-size: 1rem;
`;

const ModalSubtitle = styled.div`
  font-size: 0.78rem;
  color: var(--text-secondary);
  margin-top: 0.15rem;
`;

const CloseBtn = styled.button`
  background: none;
  border: none;
  font-size: 1.4rem;
  cursor: pointer;
  color: var(--text-secondary);
  padding: 0;
  line-height: 1;
  flex-shrink: 0;
`;

const ModalBody = styled.div`
  padding: 1rem;
  display: flex;
  flex-direction: column;
  gap: 0.65rem;
`;

const ModalRow = styled.div`
  display: flex;
  gap: 0.75rem;
  align-items: flex-start;
`;

const ModalLabel = styled.div`
  font-size: 0.72rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--text-secondary);
  min-width: 72px;
  padding-top: 0.15rem;
`;

const ModalValue = styled.div`
  font-size: 0.875rem;
  flex: 1;
`;

const ModalDivider = styled.div`
  height: 1px;
  background: #f3f4f6;
  margin: 0.1rem 0;
`;

const ModalFooter = styled.div`
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  padding: 0.75rem 1rem 1.5rem;
  border-top: 1px solid #e5e7eb;
`;

// ─── Helpers ──────────────────────────────────────────────────────────────────

function fmt(d) {
  if (!d) return '—';
  return new Date(d).toLocaleString('en-SG', {
    day: 'numeric', month: 'short', year: 'numeric',
    hour: '2-digit', minute: '2-digit',
  });
}

function fmtDate(d) {
  if (!d) return '—';
  return new Date(d).toLocaleDateString('en-SG', {
    day: 'numeric', month: 'short', year: 'numeric',
  });
}

function editorsLine(event) {
  const day = d => new Date(d).toLocaleDateString('en-GB', {
    day: 'numeric', month: 'long', year: 'numeric', timeZone: 'Asia/Singapore',
  });
  const created = event.created_by && `created by ${event.created_by} on ${day(event.created_at)}`;
  // A new event counts its creation as its last edit: nothing more to say about it.
  const edited = event.last_edited_at && event.last_edited_at > event.created_at
    && `last edited by ${event.last_edited_by || 'someone no longer on the shop'} on ${day(event.last_edited_at)}`;
  const line = [created, edited].filter(Boolean).join(', ');
  return line && line[0].toUpperCase() + line.slice(1);
}

function paymentStatusBadge(booking) {
  if (!booking.payment) return null;
  const s = booking.payment.status;
  if (s === 'paid') return <Badge $v="green">Paid</Badge>;
  if (s === 'pending') return <Badge $v="yellow">Pending payment</Badge>;
  if (s === 'cancelled') return <Badge $v="red">Payment cancelled</Badge>;
  return null;
}

// ─── Notes editor (inline) ───────────────────────────────────────────────────

function NotesCell({ epId, eventId, initialNotes, onSaved }) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(initialNotes || '');
  const [saving, setSaving] = useState(false);

  const save = async () => {
    setSaving(true);
    try {
      await consoleEventService.updateParticipant(eventId, epId, { notes: value });
      onSaved(value);
      setEditing(false);
    } catch {
      toast.error('Failed to save notes');
    } finally {
      setSaving(false);
    }
  };

  if (!editing) {
    return (
      <span
        onClick={e => { e.stopPropagation(); setEditing(true); }}
        style={{ cursor: 'text', color: value ? 'inherit' : '#9ca3af', fontSize: '0.8rem' }}
        title="Click to edit notes"
      >
        {value || 'Add note…'}
      </span>
    );
  }

  return (
    <div onClick={e => e.stopPropagation()} style={{ display: 'flex', flexDirection: 'column', gap: '0.3rem' }}>
      <textarea
        autoFocus
        rows={2}
        value={value}
        onChange={e => setValue(e.target.value)}
        style={{ fontSize: '0.8rem', padding: '0.3rem', border: '1px solid #d1d5db', borderRadius: '4px', resize: 'vertical', width: '100%', boxSizing: 'border-box' }}
      />
      <div style={{ display: 'flex', gap: '0.3rem' }}>
        <GreenBtn onClick={save} disabled={saving}>Save</GreenBtn>
        <SecondaryBtn onClick={() => { setEditing(false); setValue(initialNotes || ''); }}>Cancel</SecondaryBtn>
      </div>
    </div>
  );
}

const unslugify = (s) => s.replace(/_/g, ' ').replace(/^\w/, c => c.toUpperCase());

// ─── Extra info renderer ──────────────────────────────────────────────────────

function renderExtra(extra, schemaProps) {
  if (!extra || (Array.isArray(extra) ? extra.length === 0 : Object.keys(extra).length === 0)) return null;
  const items = Array.isArray(extra) ? extra[0] : extra;
  if (!items || Object.keys(items).length === 0) return null;
  return (
    <div style={{ fontSize: '0.75rem', color: '#6b7280' }}>
      {Object.entries(items)
        .filter(([k]) => !k.startsWith('_'))
        .map(([k, v]) => (
          <span key={k}>{unslugify(schemaProps?.[k]?.title || k)}: {String(v)}  </span>
        ))}
    </div>
  );
}

// ─── Sub-participant row ──────────────────────────────────────────────────────

function SubParticipantRow({ index, slotData, mainEmail, mainPhone, schemaProps, attendanceCell = null }) {
  const name = slotData?._name || `Participant ${index + 2}`;
  const email = slotData?._email || mainEmail;
  const phone = slotData?._phone || mainPhone;
  const extra = slotData ? Object.fromEntries(Object.entries(slotData).filter(([k]) => !k.startsWith('_'))) : {};

  return (
    <Tr $sub>
      <Td>
        <div style={{ paddingLeft: '1.25rem', display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
          <span style={{ color: '#9ca3af', fontSize: '0.75rem' }}>└</span>
          <span style={{ fontWeight: 500, fontSize: '0.82rem' }}>{name}</span>
        </div>
        {Object.keys(extra).length > 0 && (
          <div style={{ paddingLeft: '2.5rem' }}>{renderExtra(extra, schemaProps)}</div>
        )}
      </Td>
      <Td $mobileHide style={{ fontSize: '0.82rem', color: '#6b7280' }}>{email}</Td>
      <Td style={{ fontSize: '0.82rem', color: '#6b7280', whiteSpace: 'nowrap' }}>{phone || '—'}</Td>
      <Td $mobileHide></Td>
      <Td $mobileHide></Td>
      <Td $mobileHide></Td>
      <Td>{attendanceCell}</Td>
      <Td $mobileHide></Td>
      <Td $mobileHide></Td>
    </Tr>
  );
}

// ─── Mobile booking modal ─────────────────────────────────────────────────────

function BookingModal({ booking, eventId, schemaProps, onClose, onToggleAttendance, onVerify, onRemove, onNotesSaved, verifying, togglingAttendance, removing, attendanceLabel = 'Attended', renderCheckpoint }) {
  const reg = booking.payment;
  const hasPendingPayment = reg?.status === 'pending';
  const isCancelled = booking.is_cancelled;
  const slots = Array.isArray(booking.extra_json) ? booking.extra_json : [];
  const extraJsx = renderExtra(slots[0], schemaProps);

  return (
    <ModalOverlay onClick={e => { if (e.target === e.currentTarget) onClose(); }}>
      <ModalDialog>
        <ModalHeader>
          <div>
            <ModalTitle>
              {booking.first_name} {booking.last_name}
              {booking.quantity > 1 && <span style={{ fontWeight: 400, color: '#6b7280', fontSize: '0.85rem' }}> +{booking.quantity - 1}</span>}
            </ModalTitle>
            <ModalSubtitle>Registered {fmtDate(booking.registered_at)}</ModalSubtitle>
          </div>
          <CloseBtn onClick={onClose} aria-label="Close">×</CloseBtn>
        </ModalHeader>

        <ModalBody>
          <ModalRow>
            <ModalLabel>Email</ModalLabel>
            <ModalValue>
              <a href={`mailto:${booking.email}`} style={{ color: 'var(--link-text)' }}>{booking.email}</a>
            </ModalValue>
          </ModalRow>
          <ModalRow>
            <ModalLabel>Phone</ModalLabel>
            <ModalValue>
              {booking.phone_number
                ? <a href={`tel:${booking.phone_number}`} style={{ color: 'var(--link-text)' }}>{booking.phone_number}</a>
                : '—'}
            </ModalValue>
          </ModalRow>
          {booking.emergency_contact_name && (
            <ModalRow>
              <ModalLabel>Emergency</ModalLabel>
              <ModalValue style={{ fontSize: '0.82rem' }}>
                {booking.emergency_contact_name} {booking.emergency_contact_phone || ''}
              </ModalValue>
            </ModalRow>
          )}
          {extraJsx && (
            <ModalRow>
              <ModalLabel>Extra</ModalLabel>
              <ModalValue>{extraJsx}</ModalValue>
            </ModalRow>
          )}

          <ModalDivider />

          <ModalRow>
            <ModalLabel>Status</ModalLabel>
            <ModalValue>
              {isCancelled
                ? <Badge $v="red">Removed</Badge>
                : booking.is_confirmed
                  ? <Badge $v="green">Confirmed</Badge>
                  : reg
                    ? paymentStatusBadge(booking)
                    : <Badge $v="blue">Free — confirmed</Badge>
              }
              {reg?.is_group && (
                <div style={{ fontSize: '0.72rem', color: '#6b7280', marginTop: '0.2rem' }}>Group: {reg.group_reference}</div>
              )}
            </ModalValue>
          </ModalRow>
          {reg && (
            <ModalRow>
              <ModalLabel>Amount</ModalLabel>
              <ModalValue>
                {parseFloat(reg.amount) > 0
                  ? `${reg.currency} ${parseFloat(reg.amount_total).toFixed(2)}`
                  : 'Free'}
                {parseFloat(reg.donation_amount) > 0 && (
                  <div style={{ fontSize: '0.72rem', color: '#6b7280' }}>incl. {parseFloat(reg.donation_amount).toFixed(2)} donation</div>
                )}
              </ModalValue>
            </ModalRow>
          )}
          {hasPendingPayment && (
            <ModalRow>
              <ModalLabel>Proof</ModalLabel>
              <ModalValue>
                {reg.payment_proof_url ? (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.4rem' }}>
                    <img
                      src={reg.payment_proof_url}
                      alt="proof"
                      style={{ width: 80, height: 56, objectFit: 'cover', borderRadius: 4, border: '1px solid #e5e7eb', cursor: 'pointer' }}
                      onClick={() => window.open(reg.payment_proof_url, '_blank')}
                    />
                    <a href={reg.payment_proof_url} target="_blank" rel="noopener noreferrer" style={{ fontSize: '0.77rem', color: 'var(--link-text)' }}>View full size</a>
                  </div>
                ) : (
                  <span style={{ fontSize: '0.78rem', color: '#9ca3af' }}>No proof uploaded</span>
                )}
              </ModalValue>
            </ModalRow>
          )}
          {reg?.status === 'paid' && (
            <ModalRow>
              <ModalLabel>Verified</ModalLabel>
              <ModalValue style={{ fontSize: '0.82rem', color: '#15803d' }}>{fmt(reg.payment_verified_on)}</ModalValue>
            </ModalRow>
          )}

          <ModalDivider />

          <ModalRow>
            <ModalLabel>{attendanceLabel}</ModalLabel>
            <ModalValue>
              {isCancelled ? '—' : renderCheckpoint ? renderCheckpoint(booking, 0) : (
                <GreenBtn
                  style={!booking.attended ? { background: '#f9fafb', borderColor: '#d1d5db', color: '#374151' } : {}}
                  onClick={() => onToggleAttendance(booking)}
                  disabled={togglingAttendance === booking.ep_id}
                >
                  {togglingAttendance === booking.ep_id ? '…' : booking.attended ? '✓ Attended' : 'Mark attended'}
                </GreenBtn>
              )}
            </ModalValue>
          </ModalRow>
          <ModalRow>
            <ModalLabel>Notes</ModalLabel>
            <ModalValue>
              {!isCancelled ? (
                <NotesCell
                  epId={booking.ep_id}
                  eventId={eventId}
                  initialNotes={booking.notes}
                  onSaved={v => onNotesSaved(booking.ep_id, v)}
                />
              ) : '—'}
            </ModalValue>
          </ModalRow>
        </ModalBody>

        <ModalFooter>
          {hasPendingPayment && (
            <GreenBtn
              onClick={() => onVerify(booking)}
              disabled={verifying === booking.ep_id}
              style={{ padding: '0.45rem 0.9rem', fontSize: '0.84rem' }}
            >
              {verifying === booking.ep_id ? 'Verifying…' : 'Verify payment'}
            </GreenBtn>
          )}
          {!isCancelled && (
            <DangerBtn
              onClick={() => onRemove(booking)}
              disabled={removing === booking.ep_id}
              style={{ padding: '0.45rem 0.9rem', fontSize: '0.84rem' }}
            >
              {removing === booking.ep_id ? '…' : 'Remove participant'}
            </DangerBtn>
          )}
          <SecondaryBtn
            onClick={onClose}
            style={{ padding: '0.45rem 0.9rem', fontSize: '0.84rem', marginLeft: 'auto' }}
          >
            Close
          </SecondaryBtn>
        </ModalFooter>
      </ModalDialog>
    </ModalOverlay>
  );
}

// ─── Follow-up email modal ────────────────────────────────────────────────────

const DEFAULT_FOLLOWUP_SUBJECT = 'Update about {{event_title}}';
const DEFAULT_FOLLOWUP_BODY = `<p>Hi {{first_name}},</p>

<p>We're writing with an update about <strong>{{event_title}}</strong>.</p>

<p></p>

<p>See you there!</p>

<p>— Bird Society of Singapore</p>`;

const FollowupDialog = styled(ModalDialog)`
  @media (min-width: 641px) {
    width: 640px;
  }
`;

const FollowupLabel = styled.label`
  font-size: 0.8rem;
  font-weight: 500;
  color: #374151;
  display: block;
  margin-bottom: 0.3rem;
`;

const FollowupInput = styled.input`
  width: 100%;
  box-sizing: border-box;
  padding: 0.5rem 0.75rem;
  border: 1px solid #d1d5db;
  border-radius: 6px;
  font-size: 0.9rem;
  outline: none;
  &:focus { border-color: var(--link-text); box-shadow: 0 0 0 2px rgba(59,130,246,0.15); }
`;

const FollowupHint = styled.p`
  font-size: 0.75rem;
  color: var(--text-secondary);
  margin: 0.4rem 0 0;
  line-height: 1.5;
  code {
    background: #f3f4f6;
    padding: 0.05rem 0.3rem;
    border-radius: 3px;
    font-size: 0.72rem;
  }
`;

const TestRow = styled.div`
  display: flex;
  gap: 0.5rem;
  align-items: flex-end;
  flex-wrap: wrap;
  padding: 0.75rem;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
`;

// Must match FOLLOWUP_BATCH_LIMIT on the server: each request has to finish
// well inside gunicorn's 30s worker timeout.
const FOLLOWUP_BATCH_SIZE = 5;

function FollowupEmailModal({ eventId, eventTitle, confirmedCount, onClose }) {
  const [subject, setSubject] = useState(DEFAULT_FOLLOWUP_SUBJECT);
  const [body, setBody] = useState(DEFAULT_FOLLOWUP_BODY);
  const [testEmail, setTestEmail] = useState('');
  const [sendingTest, setSendingTest] = useState(false);
  // Recipients not yet emailed (null while loading), per the server's log.
  const [pending, setPending] = useState(null);
  const [alreadySent, setAlreadySent] = useState(0);
  // Set once the first batch goes out; later batches and retries reuse it so
  // nobody is emailed twice.
  const [followupId, setFollowupId] = useState(null);
  const [progress, setProgress] = useState(null);
  const [reload, setReload] = useState(0);
  const sending = progress !== null;

  useEffect(() => {
    let cancelled = false;
    consoleEventService
      .sendFollowupEmail(eventId, { dry_run: true, ...(followupId ? { followup_id: followupId } : {}) })
      .then(res => {
        if (cancelled) return;
        setPending(res.recipients);
        setAlreadySent(res.already_sent);
      })
      .catch(() => { if (!cancelled) toast.error('Failed to load recipients'); });
    return () => { cancelled = true; };
    // followupId is read only for the reload after a send.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventId, reload]);

  const bodyIsEmpty = !body || !new DOMParser().parseFromString(body, 'text/html').body.textContent.trim();

  const handleSendTest = async () => {
    const email = testEmail.trim();
    if (!email) { toast.error('Enter a test recipient email'); return; }
    if (!subject.trim()) { toast.error('Enter a subject'); return; }
    if (bodyIsEmpty) { toast.error('Write an email body first'); return; }
    setSendingTest(true);
    try {
      const data = await consoleEventService.sendFollowupEmail(eventId, { subject, body, test_email: email });
      toast.success(data?.detail || `Test email sent to ${email}`);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to send test email');
    } finally {
      setSendingTest(false);
    }
  };

  const handleSend = async () => {
    if (!subject.trim()) { toast.error('Enter a subject'); return; }
    if (bodyIsEmpty) { toast.error('Write an email body first'); return; }
    if (!pending || pending.length === 0) { toast.error('There is nobody left to email'); return; }
    if (!window.confirm(`Send this follow-up email to ${pending.length} participant(s)? This cannot be undone.`)) return;
    const total = pending.length;
    let sent = 0;
    let id = followupId;
    const failed = [];
    setProgress({ sent, total });
    try {
      for (let i = 0; i < pending.length; i += FOLLOWUP_BATCH_SIZE) {
        const batch = pending.slice(i, i + FOLLOWUP_BATCH_SIZE).map(r => r.ep_id);
        const res = await consoleEventService.sendFollowupEmail(eventId, {
          ...(id ? { followup_id: id } : {}), subject, body, ep_ids: batch,
        });
        id = res.followup_id;
        setFollowupId(id);
        sent += res.sent;
        failed.push(...res.failed);
        setProgress({ sent, total });
      }
      if (failed.length) {
        toast.error(`Sent ${sent}. Could not send to ${failed.length}: ${failed.join(', ')}`);
      } else {
        toast.success(`Follow-up email sent to ${sent} participant${sent === 1 ? '' : 's'}`);
        onClose();
        return;
      }
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Sending stopped. Send again to continue with the people not yet emailed.');
    } finally {
      setProgress(null);
    }
    // Whatever happened, the server's log says who is still waiting.
    setReload(n => n + 1);
  };

  const pendingCount = pending ? pending.length : 0;
  const sendLabel = sending
    ? `Sending… ${progress.sent}/${progress.total}`
    : pending === null
      ? 'Loading recipients…'
      : `Send to ${pendingCount} participant${pendingCount === 1 ? '' : 's'}`;

  return (
    <ModalOverlay onClick={e => { if (e.target === e.currentTarget && !sending) onClose(); }}>
      <FollowupDialog>
        <ModalHeader>
          <div>
            <ModalTitle>Send follow-up email</ModalTitle>
            <ModalSubtitle>
              {eventTitle} · {confirmedCount} confirmed participant{confirmedCount === 1 ? '' : 's'}
            </ModalSubtitle>
          </div>
          <CloseBtn onClick={onClose} disabled={sending} aria-label="Close">×</CloseBtn>
        </ModalHeader>

        <ModalBody>
          {followupId && (
            <FollowupHint>
              Already sent to {alreadySent}. Sending again continues with the {pendingCount} not yet emailed,
              using the subject and message already sent.
            </FollowupHint>
          )}
          <div>
            <FollowupLabel>Subject</FollowupLabel>
            <FollowupInput
              value={subject}
              disabled={!!followupId}
              onChange={e => setSubject(e.target.value)}
              placeholder={DEFAULT_FOLLOWUP_SUBJECT}
            />
          </div>

          <div>
            <FollowupLabel>Message</FollowupLabel>
            <RichTextEditor value={body} onChange={setBody} tables />
            <FollowupHint>
              Sent to all confirmed participants. You can insert these variables in the subject or body:{' '}
              <code>{'{{first_name}}'}</code>, <code>{'{{last_name}}'}</code>, <code>{'{{event_title}}'}</code>,{' '}
              <code>{'{{event_date}}'}</code>, <code>{'{{event_location}}'}</code>.
            </FollowupHint>
          </div>

          <TestRow>
            <div style={{ flex: 1, minWidth: 180 }}>
              <FollowupLabel>Send a test to yourself first</FollowupLabel>
              <FollowupInput
                type="email"
                value={testEmail}
                onChange={e => setTestEmail(e.target.value)}
                placeholder="you@example.com"
              />
            </div>
            <SecondaryBtn
              onClick={handleSendTest}
              disabled={sendingTest}
              style={{ padding: '0.5rem 0.9rem', fontSize: '0.84rem' }}
            >
              {sendingTest ? 'Sending…' : 'Send test'}
            </SecondaryBtn>
          </TestRow>
        </ModalBody>

        <ModalFooter>
          <PrimaryBtn
            onClick={handleSend}
            disabled={sending || pending === null}
            style={{ padding: '0.5rem 1rem', fontSize: '0.84rem' }}
          >
            {sendLabel}
          </PrimaryBtn>
          <SecondaryBtn
            onClick={onClose}
            disabled={sending}
            style={{ padding: '0.5rem 1rem', fontSize: '0.84rem', marginLeft: 'auto' }}
          >
            Cancel
          </SecondaryBtn>
        </ModalFooter>
      </FollowupDialog>
    </ModalOverlay>
  );
}

// ─── Recent activity ──────────────────────────────────────────────────────────

function EventActivity({ eventId, loads }) {
  const [entries, setEntries] = useState(null);
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    let current = true;
    consoleActivityService.forEvent(eventId)
      .then(data => current && setEntries(data))
      .catch(() => current && toast.error('Failed to load recent activity'));
    return () => { current = false; };
  }, [eventId, loads]);

  if (!entries?.length) return null;
  return (
    <section>
      <ActivityTitle>Recent activity</ActivityTitle>
      <ActivityList entries={showAll ? entries : entries.slice(0, 10)} />
      {!showAll && entries.length > 10 && (
        <SecondaryBtn onClick={() => setShowAll(true)} style={{ marginTop: '0.5rem' }}>
          Show {entries.length - 10} more
        </SecondaryBtn>
      )}
    </section>
  );
}

// ─── Component ────────────────────────────────────────────────────────────────

export default function EventManagementDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [event, setEvent] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loads, setLoads] = useState(0);
  const [verifying, setVerifying] = useState(null);
  const [togglingAttendance, setTogglingAttendance] = useState(null);
  const [removing, setRemoving] = useState(null);
  const [togglingReg, setTogglingReg] = useState(false);
  const [selectedEpId, setSelectedEpId] = useState(null);
  const [promoting, setPromoting] = useState(null);
  const [regeneratingToken, setRegeneratingToken] = useState(false);
  const [drawingLottery, setDrawingLottery] = useState(false);
  const [showLotteryPreview, setShowLotteryPreview] = useState(false);
  const [lotteryPreview, setLotteryPreview] = useState(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [confirmingDraw, setConfirmingDraw] = useState(false);
  const [reservedMemberSlots, setReservedMemberSlots] = useState('');
  const [testEmail, setTestEmail] = useState('');
  const [sendingTest, setSendingTest] = useState(false);
  const [showFollowup, setShowFollowup] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await consoleEventService.getEvent(id);
      setEvent(data);
      setLoads(n => n + 1);
    } catch {
      toast.error('Failed to load event');
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => { load(); }, [load]);

  const handleToggleAttendance = async (booking) => {
    setTogglingAttendance(booking.ep_id);
    try {
      const updated = await consoleEventService.toggleAttendance(id, booking.ep_id);
      setEvent(prev => ({
        ...prev,
        bookings: prev.bookings.map(b =>
          b.ep_id === booking.ep_id ? { ...b, attended: updated.attended } : b
        ),
      }));
    } catch {
      toast.error('Failed to update attendance');
    } finally {
      setTogglingAttendance(null);
    }
  };

  // Grouped events: this page marks the group's second checkpoint, per person.
  const handleToggleCheckpoint = async (booking, slot) => {
    setTogglingAttendance(`${booking.ep_id}:${slot}`);
    try {
      const updated = await consoleEventService.toggleGroupCheckpoint(
        event.group.id, booking.ep_id, { slot, checkpoint: 2 },
      );
      setEvent(prev => ({
        ...prev,
        bookings: prev.bookings.map(b =>
          b.ep_id === booking.ep_id ? { ...b, checkpoints: updated.checkpoints, attended: updated.attended } : b
        ),
      }));
    } catch {
      toast.error('Failed to update attendance');
    } finally {
      setTogglingAttendance(null);
    }
  };

  const checkpointLabels = event?.group?.checkpoint_labels;
  // Group check-in shown read-only above this event's own mark.
  const renderCheckpoint = checkpointLabels ? (booking, slot) => (
    <div onClick={e => e.stopPropagation()}>
      <CheckpointStatus label={checkpointLabels[0]} mark={checkpointMark(booking, slot, 1)} />
      <CheckpointButton
        mark={checkpointMark(booking, slot, 2)}
        busy={togglingAttendance === `${booking.ep_id}:${slot}`}
        onClick={() => handleToggleCheckpoint(booking, slot)}
      />
    </div>
  ) : null;

  const handleVerify = async (booking) => {
    const reg = booking.payment;
    if (!reg) return;
    const label = reg.is_group ? `group ${reg.group_reference}` : reg.reference;
    if (!window.confirm(`Verify payment for ${booking.first_name} ${booking.last_name} (${label})?`)) return;
    setVerifying(booking.ep_id);
    try {
      if (reg.is_group) {
        await consoleEventService.verifyGroup(reg.group_id);
      } else {
        await consoleEventService.verifyRegistration(reg.id);
      }
      toast.success('Payment verified');
      load();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to verify payment');
    } finally {
      setVerifying(null);
    }
  };

  const handleRemove = async (booking) => {
    if (!window.confirm(`Remove ${booking.first_name} ${booking.last_name} from this event? This cannot be undone.`)) return;
    setRemoving(booking.ep_id);
    try {
      await consoleEventService.removeParticipant(id, booking.ep_id);
      toast.success('Participant removed');
      setSelectedEpId(null);
      load();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to remove participant');
    } finally {
      setRemoving(null);
    }
  };

  const handlePromote = async (booking) => {
    if (!window.confirm(`Promote ${booking.first_name} ${booking.last_name} from the waitlist?`)) return;
    setPromoting(booking.ep_id);
    try {
      await consoleEventService.promoteFromWaitlist(id, booking.ep_id);
      toast.success('Participant promoted from waitlist');
      load();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to promote participant');
    } finally {
      setPromoting(null);
    }
  };

  const handlePromoteFromLottery = async (booking) => {
    if (!window.confirm(`Promote ${booking.first_name} ${booking.last_name} into a confirmed spot? They'll be emailed that they got a place.`)) return;
    setPromoting(booking.ep_id);
    try {
      await consoleEventService.promoteFromLottery(id, booking.ep_id);
      toast.success('Applicant promoted and notified');
      load();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to promote applicant');
    } finally {
      setPromoting(null);
    }
  };

  const handleNotesSaved = (epId, value) => {
    setEvent(prev => ({
      ...prev,
      bookings: prev.bookings.map(b =>
        b.ep_id === epId ? { ...b, notes: value } : b
      ),
    }));
  };

  const handleToggleRegistrationOpen = async () => {
    setTogglingReg(true);
    try {
      await consoleEventService.updateEvent(id, { registration_open: !event.registration_open });
      setEvent(prev => ({ ...prev, registration_open: !prev.registration_open }));
      toast.success(event.registration_open ? 'Registration closed' : 'Registration opened');
    } catch {
      toast.error('Failed to update registration status');
    } finally {
      setTogglingReg(false);
    }
  };

  const handlePreviewLotteryDraw = async (seed) => {
    setPreviewLoading(true);
    setShowLotteryPreview(true);
    try {
      const reserved = parseInt(reservedMemberSlots) || 0;
      const data = await consoleEventService.previewLotteryDraw(id, { seed, reserved_member_slots: reserved });
      setLotteryPreview(data);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to generate preview');
      setShowLotteryPreview(false);
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleConfirmDraw = async () => {
    if (!lotteryPreview) return;
    setConfirmingDraw(true);
    try {
      const reserved = parseInt(reservedMemberSlots) || 0;
      const data = await consoleEventService.runLotteryDraw(id, { seed: lotteryPreview.seed, reserved_member_slots: reserved });
      toast.success(`Draw complete — ${data.winners} winner(s), ${data.losers} not selected.`);
      setShowLotteryPreview(false);
      setLotteryPreview(null);
      load();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to confirm lottery draw');
    } finally {
      setConfirmingDraw(false);
    }
  };

  const handleSendTestEmails = async () => {
    const email = testEmail.trim();
    if (!email) {
      toast.error('Enter a recipient email address');
      return;
    }
    setSendingTest(true);
    try {
      const data = await consoleEventService.sendTestLotteryEmails(id, email);
      toast.success(data?.detail || `Test emails sent to ${email}`);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to send test emails');
    } finally {
      setSendingTest(false);
    }
  };

  const handleToggleMember = async (booking) => {
    try {
      await consoleEventService.updateParticipant(id, booking.ep_id, { is_member: !booking.is_member });
      setEvent(prev => ({
        ...prev,
        bookings: prev.bookings.map(b =>
          b.ep_id === booking.ep_id ? { ...b, is_member: !b.is_member } : b
        ),
      }));
    } catch {
      toast.error('Failed to update member status');
    }
  };

  const handleRegenerateGuideToken = async () => {
    if (!window.confirm('This will invalidate the current guide link. Continue?')) return;
    setRegeneratingToken(true);
    try {
      const data = await consoleEventService.regenerateGuideToken(id);
      setEvent(prev => ({ ...prev, guide_token: data.guide_token }));
      toast.success('Guide link regenerated');
    } catch {
      toast.error('Failed to regenerate guide link');
    } finally {
      setRegeneratingToken(false);
    }
  };

  if (loading) return <Page><LoadingText>Loading…</LoadingText></Page>;
  if (!event) return <Page><LoadingText>Event not found.</LoadingText></Page>;

  const bookings = event.bookings || [];
  const active = bookings.filter(b => !b.is_cancelled && !b.is_waitlisted && !b.is_lottery_pending && !b.is_lottery_lost);
  const confirmed = active.filter(b => b.is_confirmed);
  const pending = active.filter(b => !b.is_confirmed);
  const waitlisted = bookings.filter(b => b.is_waitlisted && !b.is_cancelled);
  const lotteryPending = bookings.filter(b => b.is_lottery_pending && !b.is_cancelled);
  const lotteryLost = bookings.filter(b => b.is_lottery_lost && !b.is_cancelled);
  const cancelled = bookings.filter(b => b.is_cancelled);
  const awaitingVerification = active.filter(b => b.payment?.status === 'pending');

  const schemaProps = event.json_schema?.properties || {};
  const selectedBooking = selectedEpId ? (bookings.find(b => b.ep_id === selectedEpId) ?? null) : null;

  const renderBookingRow = (booking) => {
    const isCancelled = booking.is_cancelled;
    const reg = booking.payment;
    const hasPendingPayment = reg?.status === 'pending';
    const slots = Array.isArray(booking.extra_json) ? booking.extra_json : [];

    return (
      <React.Fragment key={booking.ep_id}>
        <Tr
          $clickable
          style={{ opacity: isCancelled ? 0.55 : 1 }}
          onClick={() => setSelectedEpId(booking.ep_id)}
        >
          <Td>
            <div style={{ fontWeight: 500 }}>
              {booking.first_name} {booking.last_name}
              {booking.quantity > 1 && (
                <span style={{ fontSize: '0.75rem', color: '#6b7280', marginLeft: '0.3rem' }}>+{booking.quantity - 1}</span>
              )}
            </div>
            <div style={{ fontSize: '0.73rem', color: '#9ca3af' }}>
              {fmtDate(booking.registered_at)}
              {booking.emergency_contact_name && ` · EC: ${booking.emergency_contact_name} ${booking.emergency_contact_phone || ''}`}
            </div>
            {renderExtra(slots[0], schemaProps)}
          </Td>
          <Td $mobileHide style={{ fontSize: '0.82rem' }}>{booking.email}</Td>
          <Td style={{ fontSize: '0.82rem', whiteSpace: 'nowrap' }}>{booking.phone_number || '—'}</Td>
          <Td $mobileHide>
            {isCancelled
              ? <Badge $v="red">Removed</Badge>
              : booking.is_confirmed
                ? <Badge $v="green">Confirmed</Badge>
                : reg
                  ? paymentStatusBadge(booking)
                  : <Badge $v="blue">Free — confirmed</Badge>
            }
            {reg?.is_group && (
              <div style={{ fontSize: '0.72rem', color: '#6b7280', marginTop: '0.2rem' }}>
                Group: {reg.group_reference}
              </div>
            )}
          </Td>
          <Td $mobileHide style={{ whiteSpace: 'nowrap', fontSize: '0.82rem' }}>
            {reg && parseFloat(reg.amount) > 0 ? (
              <span>
                {reg.currency} {parseFloat(reg.amount_total).toFixed(2)}
                {parseFloat(reg.donation_amount) > 0 && (
                  <div style={{ fontSize: '0.71rem', color: '#6b7280' }}>
                    incl. {parseFloat(reg.donation_amount).toFixed(2)} donation
                  </div>
                )}
              </span>
            ) : reg ? 'Free' : '—'}
          </Td>
          <Td $mobileHide>
            {hasPendingPayment && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.25rem' }}>
                {reg.payment_proof_url && (
                  <a href={reg.payment_proof_url} target="_blank" rel="noopener noreferrer" style={{ fontSize: '0.77rem', color: 'var(--link-text)' }}>
                    View proof
                  </a>
                )}
                {reg.payment_proof_url ? (
                  <img
                    src={reg.payment_proof_url}
                    alt="proof"
                    style={{ width: 60, height: 40, objectFit: 'cover', borderRadius: 4, border: '1px solid #e5e7eb', cursor: 'pointer' }}
                    onClick={() => window.open(reg.payment_proof_url, '_blank')}
                  />
                ) : (
                  <span style={{ fontSize: '0.75rem', color: '#9ca3af' }}>No proof</span>
                )}
                <GreenBtn
                  onClick={e => { e.stopPropagation(); handleVerify(booking); }}
                  disabled={verifying === booking.ep_id}
                >
                  {verifying === booking.ep_id ? 'Verifying…' : 'Verify payment'}
                </GreenBtn>
              </div>
            )}
            {reg?.status === 'paid' && (
              <span style={{ fontSize: '0.75rem', color: '#15803d' }}>
                Verified {fmt(reg.payment_verified_on)}
              </span>
            )}
          </Td>
          <Td>
            {!isCancelled && renderCheckpoint && renderCheckpoint(booking, 0)}
            {!isCancelled && !renderCheckpoint && (
              <GreenBtn
                style={!booking.attended ? { background: '#f9fafb', borderColor: '#d1d5db', color: '#374151' } : {}}
                onClick={e => { e.stopPropagation(); handleToggleAttendance(booking); }}
                disabled={togglingAttendance === booking.ep_id}
              >
                {togglingAttendance === booking.ep_id ? '…' : booking.attended ? '✓ Attended' : 'Mark'}
              </GreenBtn>
            )}
          </Td>
          <Td $mobileHide style={{ minWidth: 130 }}>
            {!isCancelled && (
              <NotesCell
                epId={booking.ep_id}
                eventId={id}
                initialNotes={booking.notes}
                onSaved={v => handleNotesSaved(booking.ep_id, v)}
              />
            )}
          </Td>
          <Td $mobileHide>
            {!isCancelled && (
              <DangerBtn
                onClick={e => { e.stopPropagation(); handleRemove(booking); }}
                disabled={removing === booking.ep_id}
              >
                {removing === booking.ep_id ? '…' : 'Remove'}
              </DangerBtn>
            )}
          </Td>
        </Tr>
        {/* Sub-participant rows for qty>1 */}
        {!isCancelled && booking.quantity > 1 && slots.slice(1).map((slot, i) => (
          <SubParticipantRow
            key={`${booking.ep_id}_sub_${i}`}
            index={i}
            slotData={slot}
            mainEmail={booking.email}
            mainPhone={booking.phone_number}
            schemaProps={schemaProps}
            attendanceCell={renderCheckpoint ? renderCheckpoint(booking, i + 1) : null}
          />
        ))}
      </React.Fragment>
    );
  };

  const bookingTableHeaders = (
    <tr>
      <Th>Participant</Th>
      <Th $mobileHide>Email</Th>
      <Th>Phone</Th>
      <Th $mobileHide>Status</Th>
      <Th $mobileHide>Amount</Th>
      <Th $mobileHide>Payment</Th>
      <Th>{checkpointLabels ? checkpointLabels[1] : 'Attended'}</Th>
      <Th $mobileHide>Notes</Th>
      <Th $mobileHide></Th>
    </tr>
  );

  return (
    <Page>
      <HelpModal title="How to use: Event Detail">
        <h3>Overview</h3>
        <p>This page shows a full breakdown of one event — stats, attendees, and payment records. Tags are shown in the event header alongside the active/inactive status.</p>
        <h3>Participants</h3>
        <ul>
          <li>All bookings are listed in one table. Participants 2+ are shown as indented sub-rows under the main contact.</li>
          <li>Click <strong>Mark</strong> (or ✓ Attended) to record physical attendance.</li>
          <li>Click the notes cell to add or edit a free-text note for any participant.</li>
          <li>Click <strong>Remove</strong> to cancel a participant's spot.</li>
        </ul>
        <h3>Payment verification</h3>
        <ul>
          <li>Free-event registrations are confirmed automatically and shown as <strong>Free — confirmed</strong> — no verification needed.</li>
          <li>Pending payments show a proof thumbnail (if uploaded) and a <strong>Verify payment</strong> button.</li>
          <li>Verifying confirms the participant's spot and sends them a confirmation email.</li>
          <li>Group payments are verified once — all participants in the group are confirmed together.</li>
        </ul>
        <h3>Registration open/closed</h3>
        <p>Use the <strong>Close registration</strong> / <strong>Open registration</strong> button to pause or resume sign-ups for this specific event without deactivating it.</p>
        <h3>Follow-up email</h3>
        <p>Click <strong>Follow-up email</strong> to compose and send a one-off message to all confirmed participants — e.g. reminders, what-to-bring notes, or schedule changes. Format the body with the toolbar and insert variables like <code>{'{{first_name}}'}</code> and <code>{'{{event_title}}'}</code>. Send a test to yourself first to preview it.</p>
      </HelpModal>

      <BackLink to="/console/events">← Events</BackLink>

      <HeaderRow>
        <TitleBlock>
          <Title>{event.title}</Title>
          <MetaLine>
            <span>{fmt(event.start_date)}{event.end_date ? ` – ${fmt(event.end_date)}` : ''}</span>
            {event.location && <span>📍 {event.location}</span>}
            {parseFloat(event.price_incl_tax) > 0 && (
              <span>{event.currency} {parseFloat(event.price_incl_tax).toFixed(2)}</span>
            )}
            <Badge $v={!event.is_active ? 'red' : event.is_listed === false ? 'yellow' : 'green'}>
              {!event.is_active ? 'Inactive' : event.is_listed === false ? 'Link-only' : 'Active'}
            </Badge>
            {event.registration_required && (
              <Badge $v={event.is_registration_open ? 'blue' : 'yellow'}>
                Registration {event.is_registration_open ? 'open' : 'closed'}
              </Badge>
            )}
            {event.is_lottery && (
              <Badge $v="purple">
                Lottery {event.lottery_drawn_at ? '— drawn' : '— awaiting draw'}
              </Badge>
            )}
            {event.tags?.map(t => (
              <Badge key={t} $v="purple">{t}</Badge>
            ))}
          </MetaLine>
          {editorsLine(event) && <EditorsLine>{editorsLine(event)}</EditorsLine>}
        </TitleBlock>
        <Actions>
          {event.registration_required && (
            <SecondaryButton
              onClick={handleToggleRegistrationOpen}
              disabled={togglingReg}
              style={event.registration_open
                ? { borderColor: '#fca5a5', color: '#b91c1c' }
                : { borderColor: '#86efac', color: '#15803d' }
              }
            >
              {togglingReg ? '…' : event.registration_open ? 'Close registration' : 'Open registration'}
            </SecondaryButton>
          )}
          <SecondaryButton
            onClick={() => setShowFollowup(true)}
            style={{ display: 'flex', alignItems: 'center', gap: '0.35rem' }}
          >
            <Mail size={14} /> Follow-up email
          </SecondaryButton>
          <SecondaryButton onClick={() => navigate(`/console/events/${id}/edit`)}>
            Edit event
          </SecondaryButton>
        </Actions>
      </HeaderRow>

      {/* Stats */}
      <StatsRow>
        <StatCard>
          <StatNum $color="#15803d">{event.stats.confirmed}</StatNum>
          <StatLabel>Confirmed</StatLabel>
        </StatCard>
        <StatCard>
          <StatNum $color="#854d0e">{event.stats.pending}</StatNum>
          <StatLabel>Pending</StatLabel>
        </StatCard>
        <StatCard>
          <StatNum>{event.stats.total_unique}</StatNum>
          <StatLabel>Total bookings</StatLabel>
        </StatCard>
        {event.max_participants && (
          <StatCard>
            <StatNum>{Math.max(0, event.max_participants - event.stats.confirmed)}</StatNum>
            <StatLabel>Spots left</StatLabel>
          </StatCard>
        )}
        {event.waitlist_enabled && (
          <StatCard>
            <StatNum $color="#6d28d9">{waitlisted.length}</StatNum>
            <StatLabel>On waitlist</StatLabel>
          </StatCard>
        )}
        {event.is_lottery && !event.lottery_drawn_at && (
          <StatCard>
            <StatNum $color="#6d28d9">{lotteryPending.length}</StatNum>
            <StatLabel>Lottery entries</StatLabel>
          </StatCard>
        )}
        {event.is_lottery && event.lottery_drawn_at && (
          <StatCard>
            <StatNum $color="#9ca3af">{lotteryLost.length}</StatNum>
            <StatLabel>Not selected</StatLabel>
          </StatCard>
        )}
        {awaitingVerification.length > 0 && (
          <StatCard>
            <StatNum $color="#dc2626">{awaitingVerification.length}</StatNum>
            <StatLabel>Awaiting verification</StatLabel>
          </StatCard>
        )}
      </StatsRow>

      {/* ── Guide link ──────────────────────────────────────────────────────── */}
      {event.guide_token && (() => {
        const guideUrl = `${window.location.origin}/event/${event.guide_token}`;
        return (
          <GuideLinkBox>
            <GuideLinkLabel>Guide link</GuideLinkLabel>
            <GuideLinkUrl title={guideUrl}>{guideUrl}</GuideLinkUrl>
            <GuideLinkActions>
              <SecondaryButton
                style={{ padding: '0.3rem 0.6rem', fontSize: '0.78rem', display: 'flex', alignItems: 'center', gap: '0.3rem' }}
                onClick={() => { navigator.clipboard.writeText(guideUrl); toast.success('Copied!'); }}
              >
                <Copy size={13} /> Copy
              </SecondaryButton>
              <SecondaryButton
                style={{ padding: '0.3rem 0.6rem', fontSize: '0.78rem', display: 'flex', alignItems: 'center', gap: '0.3rem' }}
                onClick={handleRegenerateGuideToken}
                disabled={regeneratingToken}
                title="Invalidates the current link and issues a new one"
              >
                <RefreshCw size={13} /> Regenerate
              </SecondaryButton>
            </GuideLinkActions>
          </GuideLinkBox>
        );
      })()}

      {/* ── Lottery control ─────────────────────────────────────────────────── */}
      {event.is_lottery && (
        <TableCard style={{ background: '#faf5ff', borderColor: '#e9d5ff' }}>
          <div style={{ padding: '1rem 1.25rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '1rem', flexWrap: 'wrap' }}>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontSize: '0.95rem', fontWeight: 600, color: '#6d28d9', marginBottom: '0.35rem' }}>
                  Lottery {event.lottery_drawn_at ? '— drawn' : '— awaiting draw'}
                </div>
                <div style={{ fontSize: '0.82rem', color: '#4b5563', lineHeight: 1.5 }}>
                  {event.lottery_drawn_at
                    ? <>Draw was run on <strong>{fmt(event.lottery_drawn_at)}</strong>. {confirmed.length} winner{confirmed.length === 1 ? '' : 's'}, {lotteryLost.length} not selected. Winners and non-winners have been emailed.</>
                    : event.is_registration_open
                      ? <>Entries are still open. Close registration (manually or by reaching the registration end date) before running the draw.</>
                      : lotteryPending.length === 0
                        ? <>No entries yet — running the draw would have no effect.</>
                        : <>Entries are closed. Click Preview to see a random draw result before committing. You can re-shuffle for a different outcome.</>
                  }
                </div>
              </div>
              {!event.lottery_drawn_at && (
                <Button
                  onClick={() => handlePreviewLotteryDraw()}
                  disabled={drawingLottery || event.is_registration_open || lotteryPending.length === 0}
                  style={{ background: '#6d28d9', color: '#fff', borderColor: '#6d28d9' }}
                  title={event.is_registration_open ? 'Close registration first.' : ''}
                >
                  Preview lottery draw
                </Button>
              )}
            </div>
            {!event.lottery_drawn_at && lotteryPending.length > 0 && (
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginTop: '0.75rem', fontSize: '0.82rem', color: '#4b5563' }}>
                <label htmlFor="reserved-slots" style={{ whiteSpace: 'nowrap' }}>Slots reserved for members:</label>
                <input
                  id="reserved-slots"
                  type="number"
                  min="0"
                  value={reservedMemberSlots}
                  onChange={e => setReservedMemberSlots(e.target.value)}
                  placeholder="0"
                  style={{ width: 60, padding: '0.25rem 0.4rem', border: '1px solid #d1d5db', borderRadius: 4, fontSize: '0.82rem' }}
                />
                <span style={{ fontSize: '0.75rem', color: '#9ca3af' }}>
                  ({lotteryPending.filter(b => b.is_member).length} member{lotteryPending.filter(b => b.is_member).length === 1 ? '' : 's'} in pool)
                </span>
              </div>
            )}
          </div>
        </TableCard>
      )}

      {/* ── Confirmed participants ───────────────────────────────────────────── */}
      {confirmed.length > 0 && (
        <TableCard>
          <TableCardHeader>
            <TableCardTitle>Confirmed ({confirmed.length})</TableCardTitle>
          </TableCardHeader>
          <TableScroll>
            <Table>
              <thead>{bookingTableHeaders}</thead>
              <tbody>{confirmed.map(renderBookingRow)}</tbody>
            </Table>
          </TableScroll>
        </TableCard>
      )}

      {/* ── Pending ─────────────────────────────────────────────────────────── */}
      {pending.length > 0 && (
        <TableCard>
          <TableCardHeader>
            <TableCardTitle>Pending ({pending.length})</TableCardTitle>
          </TableCardHeader>
          <TableScroll>
            <Table>
              <thead>{bookingTableHeaders}</thead>
              <tbody>{pending.map(renderBookingRow)}</tbody>
            </Table>
          </TableScroll>
        </TableCard>
      )}

      {/* ── Lottery entries (awaiting draw) ────────────────────────────────── */}
      {event.is_lottery && !event.lottery_drawn_at && lotteryPending.length > 0 && (
        <TableCard>
          <TableCardHeader>
            <TableCardTitle style={{ color: '#6d28d9' }}>Lottery entries ({lotteryPending.length})</TableCardTitle>
          </TableCardHeader>
          <TableScroll>
            <Table>
              <thead>
                <tr>
                  <Th>Participant</Th>
                  <Th $mobileHide>Email</Th>
                  <Th>Phone</Th>
                  <Th $mobileHide>Qty</Th>
                  <Th>Member</Th>
                  <Th $mobileHide>Entered</Th>
                  <Th></Th>
                </tr>
              </thead>
              <tbody>
                {lotteryPending.map(booking => {
                  const slots = Array.isArray(booking.extra_json) ? booking.extra_json : [];
                  return (
                    <Tr key={booking.ep_id}>
                      <Td>
                        <div style={{ fontWeight: 500 }}>
                          {booking.first_name} {booking.last_name}
                          {booking.quantity > 1 && (
                            <span style={{ fontSize: '0.75rem', color: '#6b7280', marginLeft: '0.3rem' }}>+{booking.quantity - 1}</span>
                          )}
                        </div>
                        {renderExtra(slots[0], schemaProps)}
                      </Td>
                      <Td $mobileHide style={{ fontSize: '0.82rem' }}>{booking.email}</Td>
                      <Td style={{ fontSize: '0.82rem', whiteSpace: 'nowrap' }}>{booking.phone_number || '—'}</Td>
                      <Td $mobileHide style={{ fontSize: '0.82rem' }}>{booking.quantity}</Td>
                      <Td style={{ textAlign: 'center' }}>
                        <input
                          type="checkbox"
                          checked={booking.is_member}
                          onChange={() => handleToggleMember(booking)}
                        />
                      </Td>
                      <Td $mobileHide style={{ fontSize: '0.82rem', color: '#6b7280' }}>{fmtDate(booking.registered_at)}</Td>
                      <Td>
                        <DangerBtn
                          onClick={() => handleRemove(booking)}
                          disabled={removing === booking.ep_id}
                        >
                          {removing === booking.ep_id ? '…' : 'Remove'}
                        </DangerBtn>
                      </Td>
                    </Tr>
                  );
                })}
              </tbody>
            </Table>
          </TableScroll>
        </TableCard>
      )}

      {/* ── Lottery — not selected ─────────────────────────────────────────── */}
      {event.is_lottery && lotteryLost.length > 0 && (
        <TableCard>
          <TableCardHeader>
            <TableCardTitle style={{ color: '#9ca3af' }}>Not selected ({lotteryLost.length})</TableCardTitle>
          </TableCardHeader>
          <TableScroll>
            <Table>
              <thead>
                <tr>
                  <Th>Participant</Th>
                  <Th $mobileHide>Email</Th>
                  <Th>Phone</Th>
                  <Th $mobileHide>Qty</Th>
                  <Th $mobileHide>Entered</Th>
                  <Th></Th>
                </tr>
              </thead>
              <tbody>
                {lotteryLost.map(booking => (
                  <Tr key={booking.ep_id} style={{ opacity: 0.7 }}>
                    <Td>
                      <div style={{ fontWeight: 500 }}>
                        {booking.first_name} {booking.last_name}
                        {booking.quantity > 1 && (
                          <span style={{ fontSize: '0.75rem', color: '#6b7280', marginLeft: '0.3rem' }}>+{booking.quantity - 1}</span>
                        )}
                      </div>
                    </Td>
                    <Td $mobileHide style={{ fontSize: '0.82rem' }}>{booking.email}</Td>
                    <Td style={{ fontSize: '0.82rem', whiteSpace: 'nowrap' }}>{booking.phone_number || '—'}</Td>
                    <Td $mobileHide style={{ fontSize: '0.82rem' }}>{booking.quantity}</Td>
                    <Td $mobileHide style={{ fontSize: '0.82rem', color: '#6b7280' }}>{fmtDate(booking.registered_at)}</Td>
                    <Td>
                      <GreenBtn
                        onClick={() => handlePromoteFromLottery(booking)}
                        disabled={promoting === booking.ep_id}
                      >
                        {promoting === booking.ep_id ? '…' : 'Promote'}
                      </GreenBtn>
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          </TableScroll>
        </TableCard>
      )}

      {/* ── Waitlist ────────────────────────────────────────────────────────── */}
      {event.waitlist_enabled && waitlisted.length > 0 && (
        <TableCard>
          <TableCardHeader>
            <TableCardTitle style={{ color: '#6d28d9' }}>Waitlist ({waitlisted.length})</TableCardTitle>
          </TableCardHeader>
          <TableScroll>
            <Table>
              <thead>
                <tr>
                  <Th>Participant</Th>
                  <Th $mobileHide>Email</Th>
                  <Th>Phone</Th>
                  <Th $mobileHide>Qty</Th>
                  <Th $mobileHide>Joined</Th>
                  <Th></Th>
                </tr>
              </thead>
              <tbody>
                {waitlisted.map((booking, idx) => (
                  <Tr key={booking.ep_id}>
                    <Td>
                      <div style={{ fontWeight: 500 }}>
                        <Badge $v="purple" style={{ marginRight: '0.4rem' }}>#{idx + 1}</Badge>
                        {booking.first_name} {booking.last_name}
                        {booking.quantity > 1 && (
                          <span style={{ fontSize: '0.75rem', color: '#6b7280', marginLeft: '0.3rem' }}>+{booking.quantity - 1}</span>
                        )}
                      </div>
                    </Td>
                    <Td $mobileHide style={{ fontSize: '0.82rem' }}>{booking.email}</Td>
                    <Td style={{ fontSize: '0.82rem', whiteSpace: 'nowrap' }}>{booking.phone_number || '—'}</Td>
                    <Td $mobileHide style={{ fontSize: '0.82rem' }}>{booking.quantity}</Td>
                    <Td $mobileHide style={{ fontSize: '0.82rem', color: '#6b7280' }}>{fmtDate(booking.registered_at)}</Td>
                    <Td>
                      <div style={{ display: 'flex', gap: '0.3rem' }}>
                        <GreenBtn
                          onClick={() => handlePromote(booking)}
                          disabled={promoting === booking.ep_id}
                        >
                          {promoting === booking.ep_id ? '…' : 'Promote'}
                        </GreenBtn>
                        <DangerBtn
                          onClick={() => handleRemove(booking)}
                          disabled={removing === booking.ep_id}
                        >
                          {removing === booking.ep_id ? '…' : 'Remove'}
                        </DangerBtn>
                      </div>
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          </TableScroll>
        </TableCard>
      )}

      {/* ── Cancelled ───────────────────────────────────────────────────────── */}
      {cancelled.length > 0 && (
        <TableCard>
          <TableCardHeader>
            <TableCardTitle style={{ color: '#9ca3af' }}>Removed ({cancelled.length})</TableCardTitle>
          </TableCardHeader>
          <TableScroll>
            <Table>
              <thead>{bookingTableHeaders}</thead>
              <tbody>{cancelled.map(renderBookingRow)}</tbody>
            </Table>
          </TableScroll>
        </TableCard>
      )}

      {bookings.length === 0 && (
        <TableCard>
          <div style={{ padding: '2rem', textAlign: 'center', color: '#9ca3af', fontSize: '0.875rem' }}>
            No participants yet.
          </div>
        </TableCard>
      )}

      <EventActivity eventId={id} loads={loads} />

      {selectedBooking && (
        <BookingModal
          booking={selectedBooking}
          eventId={id}
          schemaProps={schemaProps}
          onClose={() => setSelectedEpId(null)}
          onToggleAttendance={handleToggleAttendance}
          onVerify={handleVerify}
          onRemove={handleRemove}
          onNotesSaved={handleNotesSaved}
          verifying={verifying}
          togglingAttendance={togglingAttendance}
          removing={removing}
          attendanceLabel={checkpointLabels ? checkpointLabels[1] : 'Attended'}
          renderCheckpoint={renderCheckpoint}
        />
      )}

      {showFollowup && (
        <FollowupEmailModal
          eventId={id}
          eventTitle={event.title}
          confirmedCount={confirmed.length}
          onClose={() => setShowFollowup(false)}
        />
      )}

      {showLotteryPreview && (
        <ModalOverlay onClick={e => { if (e.target === e.currentTarget && !confirmingDraw) { setShowLotteryPreview(false); setLotteryPreview(null); } }}>
          <ModalDialog style={{ width: '100%', maxWidth: 680 }}>
            <ModalHeader>
              <div>
                <ModalTitle>Lottery Draw Preview</ModalTitle>
                {lotteryPreview && (
                  <ModalSubtitle>
                    Cap: {event.max_participants ?? 'unlimited'} &middot; {lotteryPreview.winners.length + lotteryPreview.losers.length} entries &middot; {lotteryPreview.winners.reduce((s, w) => s + w.quantity, 0)} slots filled
                  </ModalSubtitle>
                )}
              </div>
              {!confirmingDraw && <CloseBtn onClick={() => { setShowLotteryPreview(false); setLotteryPreview(null); }}>&times;</CloseBtn>}
            </ModalHeader>

            <ModalBody style={{ padding: 0 }}>
              {previewLoading ? (
                <div style={{ padding: '3rem', textAlign: 'center', color: '#6b7280', fontSize: '0.875rem' }}>
                  Shuffling...
                </div>
              ) : lotteryPreview ? (
                <>
                  {lotteryPreview.winners.length > 0 && (
                    <div>
                      <div style={{ padding: '0.6rem 1rem', background: '#f0fdf4', borderBottom: '1px solid #bbf7d0', fontSize: '0.8rem', fontWeight: 600, color: '#15803d' }}>
                        Winners ({lotteryPreview.winners.length})
                      </div>
                      <TableScroll>
                        <Table>
                          <thead>
                            <tr>
                              <Th>Participant</Th>
                              <Th $mobileHide>Email</Th>
                              <Th>Qty</Th>
                            </tr>
                          </thead>
                          <tbody>
                            {lotteryPreview.winners.map(p => (
                              <Tr key={p.ep_id}>
                                <Td style={{ fontWeight: 500, fontSize: '0.85rem' }}>
                                  {p.first_name} {p.last_name}
                                  {p.quantity > 1 && <span style={{ fontSize: '0.75rem', color: '#6b7280', marginLeft: '0.3rem' }}>+{p.quantity - 1}</span>}
                                  {p.is_member && <span style={{ fontSize: '0.65rem', background: '#dbeafe', color: '#1d4ed8', padding: '1px 5px', borderRadius: 4, marginLeft: '0.4rem', fontWeight: 600 }}>Member</span>}
                                  {p.attended_before && <span style={{ fontSize: '0.65rem', background: '#fef3c7', color: '#92400e', padding: '1px 5px', borderRadius: 4, marginLeft: '0.4rem', fontWeight: 600 }}>Returning</span>}
                                </Td>
                                <Td $mobileHide style={{ fontSize: '0.82rem' }}>{p.email}</Td>
                                <Td style={{ fontSize: '0.82rem' }}>{p.quantity}</Td>
                              </Tr>
                            ))}
                          </tbody>
                        </Table>
                      </TableScroll>
                    </div>
                  )}

                  {lotteryPreview.losers.length > 0 && (
                    <div>
                      <div style={{ padding: '0.6rem 1rem', background: '#f9fafb', borderBottom: '1px solid #e5e7eb', borderTop: '1px solid #e5e7eb', fontSize: '0.8rem', fontWeight: 600, color: '#6b7280' }}>
                        Not selected ({lotteryPreview.losers.length})
                      </div>
                      <TableScroll>
                        <Table>
                          <thead>
                            <tr>
                              <Th>Participant</Th>
                              <Th $mobileHide>Email</Th>
                              <Th>Qty</Th>
                            </tr>
                          </thead>
                          <tbody>
                            {lotteryPreview.losers.map(p => (
                              <Tr key={p.ep_id} style={{ opacity: 0.7 }}>
                                <Td style={{ fontWeight: 500, fontSize: '0.85rem' }}>
                                  {p.first_name} {p.last_name}
                                  {p.quantity > 1 && <span style={{ fontSize: '0.75rem', color: '#6b7280', marginLeft: '0.3rem' }}>+{p.quantity - 1}</span>}
                                  {p.is_member && <span style={{ fontSize: '0.65rem', background: '#dbeafe', color: '#1d4ed8', padding: '1px 5px', borderRadius: 4, marginLeft: '0.4rem', fontWeight: 600 }}>Member</span>}
                                  {p.attended_before && <span style={{ fontSize: '0.65rem', background: '#fef3c7', color: '#92400e', padding: '1px 5px', borderRadius: 4, marginLeft: '0.4rem', fontWeight: 600 }}>Returning</span>}
                                </Td>
                                <Td $mobileHide style={{ fontSize: '0.82rem' }}>{p.email}</Td>
                                <Td style={{ fontSize: '0.82rem' }}>{p.quantity}</Td>
                              </Tr>
                            ))}
                          </tbody>
                        </Table>
                      </TableScroll>
                    </div>
                  )}

                  {lotteryPreview.winners.length === 0 && lotteryPreview.losers.length === 0 && (
                    <div style={{ padding: '2rem', textAlign: 'center', color: '#9ca3af', fontSize: '0.875rem' }}>
                      No pending entries to draw.
                    </div>
                  )}
                </>
              ) : null}
            </ModalBody>

            {lotteryPreview && (
              <div style={{ padding: '0.75rem 1rem', borderTop: '1px solid #e5e7eb', background: '#fafafa' }}>
                <div style={{ fontSize: '0.78rem', fontWeight: 600, color: '#374151', marginBottom: '0.4rem' }}>
                  Send test emails
                </div>
                <div style={{ fontSize: '0.7rem', color: '#9ca3af', marginBottom: '0.5rem' }}>
                  Sends one sample “won” and one “not selected” email (using random participants) to the address below. No participants are emailed and the draw is not run.
                </div>
                <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
                  <input
                    type="email"
                    value={testEmail}
                    onChange={e => setTestEmail(e.target.value)}
                    placeholder="you@example.com"
                    disabled={sendingTest}
                    style={{ flex: 1, padding: '0.45rem 0.6rem', fontSize: '0.82rem', border: '1px solid #d1d5db', borderRadius: 6 }}
                  />
                  <SecondaryButton
                    onClick={handleSendTestEmails}
                    disabled={sendingTest || !testEmail.trim()}
                    style={{ fontSize: '0.82rem', whiteSpace: 'nowrap' }}
                  >
                    {sendingTest ? 'Sending...' : 'Send test emails'}
                  </SecondaryButton>
                </div>
              </div>
            )}

            {lotteryPreview && (
              <ModalFooter style={{ justifyContent: 'space-between' }}>
                <SecondaryButton
                  onClick={() => handlePreviewLotteryDraw()}
                  disabled={previewLoading || confirmingDraw}
                  style={{ fontSize: '0.82rem' }}
                >
                  {previewLoading ? 'Shuffling...' : 'Re-shuffle'}
                </SecondaryButton>
                <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
                  <SecondaryButton
                    onClick={() => { setShowLotteryPreview(false); setLotteryPreview(null); }}
                    disabled={confirmingDraw}
                    style={{ fontSize: '0.82rem' }}
                  >
                    Cancel
                  </SecondaryButton>
                  <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end' }}>
                    <Button
                      onClick={handleConfirmDraw}
                      disabled={confirmingDraw || previewLoading || (lotteryPreview.winners.length === 0 && lotteryPreview.losers.length === 0)}
                      style={{ background: '#6d28d9', color: '#fff', borderColor: '#6d28d9', fontSize: '0.82rem' }}
                    >
                      {confirmingDraw ? 'Confirming...' : 'Confirm draw'}
                    </Button>
                    <span style={{ fontSize: '0.68rem', color: '#9ca3af', marginTop: '0.25rem' }}>
                      This will email all participants
                    </span>
                  </div>
                </div>
              </ModalFooter>
            )}
          </ModalDialog>
        </ModalOverlay>
      )}
    </Page>
  );
}
