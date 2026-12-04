import { Task, Project, Label } from '@/types';

export interface ViewProps {
  projects: Project[];
  labels: Label[];
  onTaskClick: (task: Task) => void;
}
