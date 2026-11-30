import { Button, Center } from "@mantine/core";
import { Link } from "react-router";
import { ErrorState } from "../components/ErrorState";

export function NotFoundPage() {
  return (
    <Center>
      <div>
        <ErrorState title="Page not found" message="The page you opened does not exist or has moved." />
        <Center>
          <Button component={Link} to="/" variant="light">
            Go to dashboard
          </Button>
        </Center>
      </div>
    </Center>
  );
}
