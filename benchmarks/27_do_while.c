// do-while：循环体至少执行一次，下标始终落在 [0, 3]。
int main() {
  int a[4];
  int i;
  i = 0;
  do {
    a[i] = i;      //@ expect: safe
    i = i + 1;
  } while (i < 4);
  return 0;
}
