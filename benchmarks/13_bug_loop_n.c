// n >= 5 时循环第 5 轮写 a[4]，越界。
int main(int n) {
  int a[4];
  int i;
  i = 0;
  while (i < n) {
    a[i] = 0;        //@ expect: bug
    i = i + 1;
  }
  return 0;
}
