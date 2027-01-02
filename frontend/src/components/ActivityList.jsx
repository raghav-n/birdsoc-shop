import styled from 'styled-components';

const List = styled.ul`
  list-style: none;
  margin: 0;
  padding: 0;
`;

const Entry = styled.li`
  padding: 0.6rem 0;
  border-top: 1px solid #e5e7eb;
  font-size: 0.85rem;
  overflow-wrap: anywhere;
`;

const When = styled.span`
  color: var(--text-secondary);
  font-size: 0.8rem;
  margin-left: 0.6rem;
`;

const Line = styled.div`
  color: var(--text-secondary);
  margin-top: 0.15rem;
`;

const when = (at) => new Date(at).toLocaleString('en-GB', {
  day: 'numeric', month: 'short', year: 'numeric',
  hour: 'numeric', minute: '2-digit', hour12: true, timeZone: 'Asia/Singapore',
});

const ActivityList = ({ entries }) => (
  <List>
    {entries.map((entry) => {
      const [first, ...rest] = entry.summary ? [entry.summary, ...entry.lines] : entry.lines;
      return (
        <Entry key={entry.id}>
          <div>{entry.who} {first}<When>{when(entry.at)}</When></div>
          {rest.map((line) => <Line key={line}>{line[0].toUpperCase() + line.slice(1)}</Line>)}
        </Entry>
      );
    })}
  </List>
);

export default ActivityList;
