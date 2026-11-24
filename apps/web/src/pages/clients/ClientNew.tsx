import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { createClient, type ClientPayload } from "../../api/clients";
import ClientForm from "./ClientForm";

export default function ClientNew() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const create = useMutation({
    mutationFn: (payload: ClientPayload) => createClient(payload),
    onSuccess: (created) => {
      queryClient.invalidateQueries({ queryKey: ["clients"] });
      navigate(`/clients/${created.id}`);
    },
  });

  return (
    <section>
      <h1>New client</h1>
      <div className="card">
        <ClientForm
          submitLabel="Create client"
          onSubmit={(payload) => create.mutateAsync(payload)}
        />
      </div>
    </section>
  );
}
