import { TodoBadge } from '../app/TodoBadge'
import { TODOS } from '../app/todos'

/** Settings: the "Not built yet" table comes straight from `todos.ts`. */
export function SettingsPage() {
  return (
    <>
      <p className="page-note">
        Adapter instances: <TodoBadge needs="/api/instances" id="settings-instances" />
      </p>
      <h3>Not built yet</h3>
      <table className="todo-table">
        <thead>
          <tr>
            <th scope="col">Page</th>
            <th scope="col">What</th>
            <th scope="col">Needs</th>
            <th scope="col">Roadmap</th>
          </tr>
        </thead>
        <tbody>
          {TODOS.map((todo) => (
            <tr key={todo.id}>
              <td>{todo.page}</td>
              <td>{todo.text}</td>
              <td>{todo.needs}</td>
              <td>{todo.roadmap}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  )
}
