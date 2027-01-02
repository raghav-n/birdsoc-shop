import { useEffect, useState } from 'react';
import styled from 'styled-components';
import toast from 'react-hot-toast';
import { consoleActivityService } from '../services/consoleActivity';
import ActivityList from '../components/ActivityList';

const Page = styled.div`
  max-width: 720px;
  margin: 4rem auto;
  padding: 0 1.5rem;
`;

const Title = styled.h1`
  font-size: 1.5rem;
  font-weight: 600;
  margin-bottom: 0.5rem;
  color: var(--text-primary);
`;

const Subtitle = styled.p`
  color: var(--text-secondary);
  margin-bottom: 1rem;
  font-size: 0.95rem;
`;

const Choice = styled.label`
  display: flex;
  align-items: center;
  gap: 0.4rem;
  font-size: 0.875rem;
  margin-bottom: 1.25rem;
  cursor: pointer;
`;

const MoreBtn = styled.button`
  margin-top: 1rem;
  padding: 0.45rem 0.9rem;
  border: 1px solid #e5e5e5;
  border-radius: 7px;
  background: #fff;
  font-size: 0.85rem;
  cursor: pointer;

  &:disabled { opacity: 0.5; cursor: default; }
`;

const StaffActivity = () => {
  const [system, setSystem] = useState(false);
  const [entries, setEntries] = useState(null);
  const [next, setNext] = useState(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let current = true;
    consoleActivityService.list({ system })
      .then((data) => {
        if (!current) return;
        setEntries(data.results);
        setNext(data.next);
      })
      .catch(() => current && toast.error('Failed to load the activity list'));
    return () => { current = false; };
  }, [system]);

  const more = async () => {
    setLoading(true);
    try {
      const data = await consoleActivityService.list({ before: next, system });
      setEntries((prev) => [...prev, ...data.results]);
      setNext(data.next);
    } catch {
      toast.error('Failed to load more');
    } finally {
      setLoading(false);
    }
  };

  return (
    <Page>
      <Title>Staff activity</Title>
      <Subtitle>What was changed in the shop, and by whom, newest first.</Subtitle>
      <Choice>
        <input type="checkbox" checked={system} onChange={(e) => setSystem(e.target.checked)} />
        Include what the shop did by itself
      </Choice>
      {entries === null && <Subtitle>Loading…</Subtitle>}
      {entries?.length === 0 && <Subtitle>Nothing yet.</Subtitle>}
      {entries?.length > 0 && <ActivityList entries={entries} />}
      {next && (
        <MoreBtn onClick={more} disabled={loading}>{loading ? 'Loading…' : 'Show older'}</MoreBtn>
      )}
    </Page>
  );
};

export default StaffActivity;
